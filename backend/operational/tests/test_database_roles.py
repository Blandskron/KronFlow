"""Each service reaches only its own schemas, also after upgrading a database owned by the superuser."""

from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session

from app.core.database import Base
from app.public_models.tenant_runtime import TenantRuntime
from app.services.tenant_provisioning_service import migrate_all_tenants, purge_tenant_schema
from test_message_identity import PostgresCase
import test_tenant_upgrade_matrix as matrix

SCRIPT = Path(__file__).resolve().parents[3] / "deploy/bootstrap/database_roles.sql"
AUTH, OPERATIONAL = "kronflow_auth_service", "kronflow_operational_service"
FOREIGN = """
    SELECT s.nspname || '.' || s.name FROM (
        SELECT n.nspname, c.relname::text AS name, c.relowner AS owner FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        UNION ALL SELECT n.nspname, p.proname, p.proowner FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        UNION ALL SELECT n.nspname, '', n.nspowner FROM pg_namespace n WHERE n.nspname <> 'public'
    ) s JOIN pg_roles r ON r.oid = s.owner
    WHERE (s.nspname = 'auth_' AND r.rolname <> :auth)
       OR ((s.nspname IN ('operational', 'public') OR s.nspname LIKE 'tenant\\_%') AND r.rolname <> :operational)
"""


class DatabaseRoleTests(PostgresCase):
    seed_version = matrix.TenantUpgradeMatrixTests.seed_version

    def assign(self):
        self.pg(
            "psql", "-X", "-d", self.engine.url.set(drivername="postgresql").render_as_string(),
            "-v", f"auth_role={AUTH}", "-v", f"operational_role={OPERATIONAL}",
            "-v", "auth_password=synthetic-a'\"%", "-v", "operational_password=synthetic-o",
            "-v", "auth_schema=auth_", "-v", "operational_schema=operational", "-f", str(SCRIPT),
        )

    def connect(self, role):
        engine = create_engine(self.engine.url.set(username=role))
        self.addCleanup(engine.dispose)
        return engine

    def denied(self, engine, statement):
        with self.subTest(role=engine.url.username, statement=statement), self.assertRaises(ProgrammingError) as caught:
            with engine.begin() as connection:
                connection.execute(text(statement))
        self.assertIn(caught.exception.orig.sqlstate, {"42501"})

    def foreign(self):
        with self.engine.connect() as connection:
            return connection.scalars(text(FOREIGN), {"auth": AUTH, "operational": OPERATIONAL}).all()

    def test_upgraded_database_is_split_and_still_provisions_migrates_and_purges(self):
        with self.engine.begin() as connection:
            for statement in (
                "CREATE ROLE previous_owner",
                "CREATE SCHEMA auth_",
                "CREATE TABLE auth_.accounts (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, email text)",
                "CREATE TABLE auth_.serial_table (id serial PRIMARY KEY)",
                "CREATE SEQUENCE auth_.loose",
                "CREATE SCHEMA operational",
                "CREATE TABLE operational.old_table (id int)",
                "CREATE SCHEMA customer_reports",
                "CREATE TABLE customer_reports.kept (id int)",
                "GRANT USAGE ON SCHEMA auth_ TO PUBLIC",
            ):
                connection.execute(text(statement))
        schemas = {version: self.seed_version(version, version) for version in range(3, 23)}
        with self.engine.begin() as connection:
            # A tenant left behind by an older installation with another owner.
            connection.execute(text(f"ALTER SCHEMA {schemas[3]} OWNER TO previous_owner"))
            connection.execute(text(f"ALTER TABLE {schemas[3]}.clientes OWNER TO previous_owner"))

        self.assertTrue(self.foreign())
        self.assign()
        self.assertEqual(self.foreign(), [])
        auth, operational = self.connect(AUTH), self.connect(OPERATIONAL)

        with auth.begin() as connection:
            connection.execute(text("INSERT INTO auth_.accounts (email) VALUES ('synthetic@example.com')"))
            connection.execute(text("INSERT INTO auth_.serial_table DEFAULT VALUES"))
            connection.execute(text("ALTER TABLE auth_.accounts ADD COLUMN added int"))
        for statement in (
            f"SELECT * FROM {schemas[22]}.clientes", "SELECT * FROM operational.old_table",
            "SELECT * FROM public.tenant_runtime", "CREATE SCHEMA tenant_forged", "CREATE TABLE public.forged (id int)",
            f"SET ROLE {OPERATIONAL}", "CREATE ROLE forged", f"DROP SCHEMA {schemas[22]} CASCADE",
            "SELECT * FROM customer_reports.kept",
        ):
            self.denied(auth, statement)
        for statement in (
            "SELECT * FROM auth_.accounts", "CREATE TABLE auth_.forged (id int)", "DROP SCHEMA auth_ CASCADE",
            f"SET ROLE {AUTH}", "CREATE ROLE forged", "ALTER ROLE CURRENT_USER SUPERUSER",
            "SELECT * FROM customer_reports.kept",
        ):
            self.denied(operational, statement)

        for _ in range(2):
            with Session(operational) as db:
                result = migrate_all_tenants(db)
                self.assertEqual((result["success"], result["failed"]), (20, 0), result)
        with Session(operational) as db:
            self.assertTrue(purge_tenant_schema(db, 3)["purged"])
            self.assertEqual(len(db.scalars(select(TenantRuntime.id)).all()), 19)

        # Going back to the superuser works, and what it creates meanwhile is handed over next time.
        with Session(self.engine) as db:
            self.assertEqual(migrate_all_tenants(db)["failed"], 0)
        self.seed_version(5, 105)
        self.assertTrue(self.foreign())
        self.assign()
        self.assertEqual(self.foreign(), [])
        with Session(operational) as db:
            self.assertEqual(migrate_all_tenants(db)["failed"], 0)

    def test_new_database_is_filled_by_the_services_themselves(self):
        name = "fresh_roles"
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
        previous = type(self).engine
        type(self).engine = create_engine(previous.url.set(database=name))
        try:
            self.assign()
            operational = self.connect(OPERATIONAL)
            Base.metadata.create_all(operational, tables=[t for t in Base.metadata.sorted_tables if t.schema in (None, "public")])
            self.assertEqual(self.foreign(), [])
            with self.assertRaises(DBAPIError), self.connect(AUTH).begin() as connection:
                connection.execute(text("SELECT * FROM public.tenant_runtime"))
        finally:
            type(self).engine.dispose()
            type(self).engine = previous
