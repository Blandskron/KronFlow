"""PostgreSQL write fence and row capture for the opt-in facade, including non-HTTP ORM jobs.

Everything here is installed by `admin_writer arm` and removed by `disarm`, so a normal
installation has no extra tables, triggers or Django migrations.
"""

import json
from datetime import datetime, timezone

from django.db import connection, models
from psycopg import sql

from .admin_export import FIELDS

PARENTS = {
    # Rows whose tenant is only known through another table.
    "role_permissions": ("iam_tenant_role", "role_id"),
    "membership_roles": ("iam_tenant_membership", "membership_id"),
}


def protected_tables():
    from django.apps import apps

    return {section: apps.get_model(model)._meta.db_table for section, (model, _) in FIELDS.items()}


def user_table():
    from django.contrib.auth import get_user_model

    return get_user_model()._meta.db_table


def armed():
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT t.tgname, c.relname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND t.tgname IN ('kf_admin_fence', 'kf_admin_capture')
              AND t.tgenabled='O'
        """)
        found = set(cursor.fetchall())
    tables = set(protected_tables().values())
    return found == {("kf_admin_fence", t) for t in tables} | {
        ("kf_admin_capture", t) for t in tables | {user_table()}
    }


def install():
    with connection.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE kf_admin_capture (
                seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, txid bigint NOT NULL,
                section text NOT NULL, row_id bigint NOT NULL, old jsonb, new jsonb
            );
            CREATE INDEX kf_admin_capture_txid ON kf_admin_capture (txid);
            CREATE TABLE kf_admin_ledger (change_id text PRIMARY KEY);
            CREATE FUNCTION kf_admin_require_facade() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF coalesce(current_setting('kronflow.admin_facade', true), '') NOT IN ('enabled', 'capture') THEN
                    RAISE EXCEPTION 'administrative writes require the facade';
                END IF;
                RETURN NULL;
            END $$;
            CREATE FUNCTION kf_admin_capture_row() RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE
                before jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
                after jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
                parent bigint;
            BEGIN
                IF TG_ARGV[0] = 'actors' THEN
                    -- Only existence and state matter: sign-ins and profile edits pass freely.
                    before := before - ARRAY(SELECT jsonb_object_keys(before) EXCEPT SELECT unnest(ARRAY['id', 'is_active']));
                    after := after - ARRAY(SELECT jsonb_object_keys(after) EXCEPT SELECT unnest(ARRAY['id', 'is_active']));
                    IF before IS NOT DISTINCT FROM after THEN
                        RETURN NULL;
                    END IF;
                    IF coalesce(current_setting('kronflow.admin_facade', true), '') NOT IN ('enabled', 'capture') THEN
                        RAISE EXCEPTION 'administrative writes require the facade';
                    END IF;
                END IF;
                IF current_setting('kronflow.admin_facade', true) IS DISTINCT FROM 'capture' THEN
                    RETURN NULL;
                END IF;
                IF TG_NARGS > 1 THEN
                    EXECUTE format('SELECT tenant_id FROM %I WHERE id = $1', TG_ARGV[1])
                        INTO STRICT parent USING (coalesce(after, before) ->> TG_ARGV[2])::bigint;
                    before := before || jsonb_build_object('tenant_id', parent);
                    after := after || jsonb_build_object('tenant_id', parent);
                END IF;
                INSERT INTO kf_admin_capture (txid, section, row_id, old, new) VALUES (
                    txid_current(), TG_ARGV[0], (coalesce(after, before) ->> 'id')::bigint,
                    before - 'token_hash', after - 'token_hash');
                RETURN NULL;
            END $$;
        """)
        for section, name in {**protected_tables(), "actors": user_table()}.items():
            arguments = sql.SQL(", ").join(sql.Literal(v) for v in (section, *PARENTS.get(section, ())))
            cursor.execute(
                sql.SQL("""
                CREATE TRIGGER kf_admin_capture AFTER INSERT OR UPDATE OR DELETE ON {}
                FOR EACH ROW EXECUTE FUNCTION kf_admin_capture_row({})
            """).format(sql.Identifier(name), arguments)
            )
        for name in protected_tables().values():
            cursor.execute(
                sql.SQL("""
                CREATE TRIGGER kf_admin_fence BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {}
                FOR EACH STATEMENT EXECUTE FUNCTION kf_admin_require_facade()
            """).format(sql.Identifier(name))
            )


def uninstall():
    with connection.cursor() as cursor:
        for name in protected_tables().values():
            cursor.execute(sql.SQL("DROP TRIGGER kf_admin_fence ON {}").format(sql.Identifier(name)))
        for name in (*protected_tables().values(), user_table()):
            cursor.execute(sql.SQL("DROP TRIGGER kf_admin_capture ON {}").format(sql.Identifier(name)))
        cursor.execute("DROP FUNCTION kf_admin_require_facade(), kf_admin_capture_row()")
        cursor.execute("DROP TABLE kf_admin_capture, kf_admin_ledger")


def capture():
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL kronflow.admin_facade = 'capture'")


def created(section, row_id):
    """Whether this transaction inserted the row."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM kf_admin_capture WHERE txid = txid_current() AND section = %s AND row_id = %s AND old IS NULL",
            [section, row_id],
        )
        return cursor.fetchone() is not None


def contract(section, row):
    """One captured row as the snapshot would export it."""
    from django.apps import apps

    if row is None:
        return None
    if section == "actors":
        return {"id": row["id"], "issuer": "kronflow-auth", "subject": str(row["id"]), "is_active": row["is_active"]}
    model, fields = FIELDS[section]
    result = {"id": row["id"]}
    for path in fields.split():
        name = path.split("__")[-1]
        value = row[name]
        if value is not None and "__" not in path:
            if isinstance(apps.get_model(model)._meta.get_field(name), models.DateTimeField):
                value = datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
        result[name] = value
    return result


def drain():
    """Take this transaction's changes: the first and last version of each row."""
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM kf_admin_capture WHERE txid = txid_current() RETURNING seq, section, row_id, old::text, new::text"
        )
        rows = sorted(cursor.fetchall())
    net = {}
    for _, section, row_id, old, new in rows:
        first = net.get((section, row_id), (old,))[0]
        net[section, row_id] = (first, new)
    changed = []
    for (section, _), versions in net.items():
        old, new = (contract(section, json.loads(v) if v else None) for v in versions)
        if old != new:
            changed.append({"table": section, "old": old, "new": new})
    return changed


def lock_change(change_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('kf_admin:' || %s, 0))", [change_id])


def record(change_id):
    """The ledger row commits or disappears together with the change it names."""
    lock_change(change_id)
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO kf_admin_ledger VALUES (%s)", [change_id])


def committed(change_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM kf_admin_ledger WHERE change_id = %s", [change_id])
        return cursor.fetchone() is not None


def forget(change_id):
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM kf_admin_ledger WHERE change_id = %s", [change_id])
