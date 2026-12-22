"""PostgreSQL write fence for the opt-in pilot, including non-HTTP ORM jobs."""

from django.db import connection
from psycopg import sql

from .admin_export import FIELDS


def protected_tables():
    from django.apps import apps

    return [apps.get_model(model)._meta.db_table for model, _ in FIELDS.values()]


def armed():
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND t.tgname='kf_admin_fence' AND t.tgenabled='O'
        """)
        return {row[0] for row in cursor.fetchall()} == set(protected_tables())


def install():
    with connection.cursor() as cursor:
        cursor.execute("""
            CREATE FUNCTION kf_admin_require_facade() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF current_setting('kronflow.admin_facade', true) IS DISTINCT FROM 'enabled' THEN
                    RAISE EXCEPTION 'administrative writes require the facade';
                END IF;
                RETURN NULL;
            END $$
        """)
        for name in protected_tables():
            cursor.execute(
                sql.SQL("""
                CREATE TRIGGER kf_admin_fence BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {}
                FOR EACH STATEMENT EXECUTE FUNCTION kf_admin_require_facade()
            """).format(sql.Identifier(name))
            )


def uninstall():
    with connection.cursor() as cursor:
        for name in protected_tables():
            cursor.execute(
                sql.SQL("DROP TRIGGER kf_admin_fence ON {}").format(
                    sql.Identifier(name)
                )
            )
        cursor.execute("DROP FUNCTION kf_admin_require_facade()")
