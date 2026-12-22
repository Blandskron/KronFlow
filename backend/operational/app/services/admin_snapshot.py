"""Administrative tables and their import contract.

They live in their own schema, outside Base and every tenant schema. See admin_migrations.
"""

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    select,
)
from sqlalchemy.types import TypeDecorator

VERSION = "kronflow-admin/v1"
SCHEMA = "product_admin"
# A set of rows is written in any order and checked as a whole, still inside the transaction.
DEFERRABLE = {"deferrable": True, "initially": "IMMEDIATE"}
metadata = MetaData(schema=SCHEMA)


class Moment(TypeDecorator):
    """timestamptz in PostgreSQL, canonical UTC ISO text everywhere else."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(
            self.impl if dialect.name == "postgresql" else String(40)
        )

    def process_bind_param(self, value, dialect):
        if value is None or dialect.name != "postgresql":
            return value
        return datetime.fromisoformat(value)

    def process_result_value(self, value, dialect):
        if value is None or dialect.name != "postgresql":
            return value
        return value.astimezone(timezone.utc).isoformat()


def bind(engine):
    """Offline checks use SQLite, which has no schemas."""
    if (
        engine.dialect.name == "postgresql"
        or "schema_translate_map" in engine.get_execution_options()
    ):
        return engine
    return engine.execution_options(schema_translate_map={SCHEMA: None})


def table(name, *fields):
    return Table(
        name,
        metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=False),
        *fields,
    )


def text(name, size, optional=False):
    return Column(name, String(size), nullable=optional)


def moment(name, optional=False):
    return Column(name, Moment, nullable=optional)


def ref(name, target, optional=False, index=False):
    return Column(
        name,
        BigInteger,
        ForeignKey(target + ".id", **DEFERRABLE),
        nullable=optional,
        index=index,
    )


def timestamps():
    return moment("created_at"), moment("updated_at")


manifest = table("manifest", text("version", 32), text("digest", 64))
actors = table(
    "actors",
    text("issuer", 255),
    text("subject", 32),
    Column("is_active", Boolean, nullable=False),
    UniqueConstraint("issuer", "subject"),
)
permissions = table(
    "permissions",
    text("code", 96),
    text("resource", 64),
    text("action", 64),
    text("description", 255),
    moment("created_at"),
    UniqueConstraint("code"),
)
tenants = table(
    "tenants",
    text("slug", 120),
    text("name", 180),
    text("legal_name", 220),
    text("tax_id", 64),
    text("logo_url", 200),
    text("country", 2),
    text("privacy_jurisdiction", 16),
    text("dpo_contact_email", 254),
    text("privacy_policy_url", 200),
    text("status", 16),
    text("plan", 24),
    text("subscription_status", 24),
    text("subscription_provider", 64),
    text("subscription_external_id", 160),
    moment("subscription_current_period_end", True),
    moment("pending_purge_at", True),
    moment("purge_after", True),
    ref("created_by_id", "actors", True),
    *timestamps(),
    UniqueConstraint("slug"),
)
memberships = table(
    "memberships",
    ref("tenant_id", "tenants"),
    ref("user_id", "actors", index=True),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    moment("joined_at", True),
    moment("revoked_at", True),
    *timestamps(),
    UniqueConstraint("tenant_id", "user_id"),
    UniqueConstraint("tenant_id", "id"),
)
roles = table(
    "roles",
    ref("tenant_id", "tenants"),
    text("code", 64),
    text("name", 128),
    text("description", 255),
    Column("is_system", Boolean, nullable=False),
    *timestamps(),
    UniqueConstraint("tenant_id", "code"),
    UniqueConstraint("tenant_id", "id"),
)
invitations = table(
    "invitations",
    ref("tenant_id", "tenants", index=True),
    text("email", 254),
    text("role_code", 64),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    ref("accepted_by_id", "actors", True),
    moment("expires_at"),
    moment("accepted_at", True),
    moment("rejected_at", True),
    moment("revoked_at", True),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_code"], ["roles.tenant_id", "roles.code"], **DEFERRABLE
    ),
)
role_permissions = table(
    "role_permissions",
    ref("tenant_id", "tenants", index=True),
    Column("role_id", BigInteger, nullable=False),
    ref("permission_id", "permissions"),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], **DEFERRABLE
    ),
    UniqueConstraint("role_id", "permission_id"),
)
membership_roles = table(
    "membership_roles",
    ref("tenant_id", "tenants", index=True),
    Column("role_id", BigInteger, nullable=False),
    Column("membership_id", BigInteger, nullable=False),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], **DEFERRABLE
    ),
    ForeignKeyConstraint(
        ["tenant_id", "membership_id"],
        ["memberships.tenant_id", "memberships.id"],
        **DEFERRABLE,
    ),
    UniqueConstraint("membership_id", "role_id"),
)

writer = Table(
    "writer",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("mode", String(24), nullable=False),
    # Changes of writer only. Data changes are guarded row by row.
    Column("revision", Integer, nullable=False),
)

GLOBAL = (actors, permissions)
SCOPED = (tenants, memberships, roles, invitations, role_permissions, membership_roles)
STATES = {
    tenants: {"active", "suspended", "archived", "pending_purge"},
    memberships: {"active", "suspended", "invited", "revoked"},
    invitations: {"pending", "accepted", "rejected", "expired", "revoked"},
}


class SnapshotError(ValueError):
    pass


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SnapshotError("duplicate JSON key")
        result[key] = value
    return result


def valid(column, value):
    if value is None:
        return column.nullable
    if isinstance(column.type, BigInteger):
        return type(value) is int and 0 < value < 2**63
    if isinstance(column.type, Boolean):
        return type(value) is bool
    if not isinstance(value, str):
        return False
    if isinstance(column.type, Moment):
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return False
        # One spelling per instant: rows are compared as text on both sides.
        return (
            moment.tzinfo is not None
            and moment.astimezone(timezone.utc).isoformat() == value
        )
    return len(value) <= column.type.length and "\x00" not in value


def check_row(target, item):
    if (
        not isinstance(item, dict)
        or set(item) != set(target.c.keys())
        or not all(valid(col, item[col.name]) for col in target.c)
    ):
        raise SnapshotError(f"invalid fields in {target.name}")
    if target is actors and (
        item["issuer"] != "kronflow-auth" or item["subject"] != str(item["id"])
    ):
        raise SnapshotError("invalid legacy actor")
    if target in STATES and item["status"] not in STATES[target]:
        raise SnapshotError("invalid status")
    if (
        target is memberships
        and item["revoked_at"]
        and item["status"] not in {"revoked", "suspended"}
    ):
        raise SnapshotError("inconsistent revocation")


def parse_snapshot(raw):
    try:
        doc = json.loads(raw, object_pairs_hook=unique_keys)
    except (UnicodeError, json.JSONDecodeError):
        raise SnapshotError("invalid JSON") from None
    tables = GLOBAL + SCOPED
    if (
        not isinstance(doc, dict)
        or doc.get("version") != VERSION
        or set(doc) != {"version", *(t.name for t in tables)}
    ):
        raise SnapshotError("invalid version or sections")
    rows = {}
    for target in tables:
        items = doc[target.name]
        if not isinstance(items, list):
            raise SnapshotError("expected list")
        rows[target] = {}
        for item in items:
            check_row(target, item)
            if item["id"] in rows[target]:
                raise SnapshotError(f"duplicate id in {target.name}")
            rows[target][item["id"]] = item
    # Validate every unique and foreign key, including tenant pairs, before the first write.
    indexes = {}
    for target in tables:
        for constraint in target.constraints:
            if isinstance(constraint, UniqueConstraint):
                keys = tuple(constraint.columns.keys())
                index = {tuple(row[k] for k in keys) for row in rows[target].values()}
                if len(index) != len(rows[target]):
                    raise SnapshotError(f"duplicate in {target.name}")
                indexes[target, keys] = index
    for target in tables:
        for fk in target.foreign_key_constraints:
            keys = tuple(e.column.name for e in fk.elements)
            index = (
                rows[fk.referred_table]
                if keys == ("id",)
                else indexes[fk.referred_table, keys]
            )
            for row in rows[target].values():
                values = tuple(row[e.parent.name] for e in fk.elements)
                if values == (None,):
                    continue
                if (values[0] if keys == ("id",) else values) not in index:
                    raise SnapshotError(f"orphan or tenant mismatch in {target.name}")
    return rows


def write_group(conn, group, expected, resume):
    for target in group:
        if resume:
            actual = {r["id"]: dict(r) for r in conn.execute(select(target)).mappings()}
            if actual != expected[target]:
                raise SnapshotError(f"destination drift in {target.name}")
        elif expected[target]:
            conn.execute(target.insert(), list(expected[target].values()))


def import_snapshot(engine, raw):
    """Commit global rows once and each tenant atomically. Never update or delete.

    The schema must already be migrated, and the writer never switched.
    """
    engine = bind(engine)
    rows = parse_snapshot(raw)
    digest = hashlib.sha256(raw).hexdigest()
    batches = {key: {t: {} for t in SCOPED} for key in rows[tenants]}
    for target in SCOPED:
        for key, row in rows[target].items():
            batches[row.get("tenant_id", key)][target][key] = row
    with engine.begin() as conn:
        if conn.scalar(select(writer.c.revision).with_for_update()) != 0:
            raise SnapshotError("the store is already in use")
        current = conn.execute(select(manifest)).mappings().one_or_none()
        if current is None:
            if any(
                conn.execute(select(t.c.id).limit(1)).first() for t in GLOBAL + SCOPED
            ):
                raise SnapshotError("unmanaged destination")
            conn.execute(manifest.insert().values(id=1, version=VERSION, digest=digest))
        elif current["digest"] != digest or current["version"] != VERSION:
            raise SnapshotError("different snapshot")
        write_group(conn, GLOBAL, rows, current is not None)
        completed = set(conn.scalars(select(tenants.c.id)))
        if not completed <= batches.keys():
            raise SnapshotError("unexpected tenant")
        if completed:
            committed = {
                target: {
                    key: row
                    for key, row in rows[target].items()
                    if row.get("tenant_id", key) in completed
                }
                for target in SCOPED
            }
            write_group(conn, SCOPED, committed, True)
    for key, batch in batches.items():
        if key not in completed:
            with engine.begin() as conn:
                write_group(conn, SCOPED, batch, False)
    with engine.begin() as conn:
        write_group(conn, GLOBAL + SCOPED, rows, True)
    return {
        "inactive_actors": sum(not row["is_active"] for row in rows[actors].values()),
        "tenants": {
            key: {
                **{t.name: len(batch[t]) for t in SCOPED},
                "status": batch[tenants][key]["status"],
                "revoked": sum(
                    r["status"] == "revoked" for r in batch[memberships].values()
                ),
            }
            for key, batch in batches.items()
        },
    }
