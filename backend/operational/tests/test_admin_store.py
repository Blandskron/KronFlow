"""The administrative store on PostgreSQL, and the companies that other tests start from."""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.services import admin_migrations as migrations
from app.services import admin_snapshot as s
from app.services import admin_writer as w
from app.services.admin_snapshot import SnapshotError
from app.services.company_store import changing
from app.services.identity_authority import links
from test_message_identity import PostgresCase

NOW = "2026-12-21T00:00:00+00:00"


def sample():
    doc = {
        "actors": [
            {"id": 9, "subject": "9", "issuer": "kronflow", "is_active": False}
        ],
        "permissions": [
            {
                "id": 6,
                "code": "crm.manage",
                "resource": "crm",
                "action": "manage",
                "description": "",
                "created_at": NOW,
            }
        ],
        "tenants": [],
        "memberships": [],
        "roles": [],
        "invitations": [],
        "membership_roles": [],
        "role_permissions": [],
    }
    for key in (1, 2):
        tenant = {
            "id": key,
            "slug": f"lab-{key}",
            "name": "Lab",
            "legal_name": "Lab",
            "tax_id": "",
            "logo_url": "",
            "country": "CL",
            "privacy_jurisdiction": "CL",
            "dpo_contact_email": "",
            "privacy_policy_url": "",
            "status": "active" if key == 1 else "pending_purge",
            "plan": "free",
            "subscription_status": "free",
            "subscription_provider": "",
            "subscription_external_id": "",
            "subscription_current_period_end": None,
            "pending_purge_at": None,
            "purge_after": None,
            "created_by_id": 9,
            "created_at": NOW,
            "updated_at": NOW,
        }
        doc["tenants"].append(tenant)
        fields = {"id": key, "tenant_id": key, "created_at": NOW}
        doc["memberships"].append(
            dict(
                **fields,
                user_id=9,
                status="revoked",
                invited_by_id=None,
                joined_at=None,
                revoked_at=NOW,
                updated_at=NOW,
            )
        )
        doc["roles"].append(
            dict(
                **fields,
                code="VIEWER",
                name="Viewer",
                description="",
                is_system=True,
                updated_at=NOW,
            )
        )
        doc["invitations"].append(
            dict(
                **fields,
                email="lab@example.com",
                role_code="VIEWER",
                status="revoked",
                invited_by_id=9,
                accepted_by_id=None,
                accepted_at=None,
                rejected_at=None,
                revoked_at=NOW,
                expires_at=NOW,
            )
        )
        doc["membership_roles"].append(dict(**fields, membership_id=key, role_id=key))
        doc["role_permissions"].append(dict(**fields, permission_id=6, role_id=key))
    return doc


def fill(engine, doc):
    """A store in use, with these rows."""
    migrations.migrate(engine)
    with s.bind(engine).begin() as conn:
        for table in s.GLOBAL + s.SCOPED:
            conn.execute(table.insert(), doc[table.name])
        conn.execute(s.writer.update().values(mode="product", revision=1))


def link(engine, actor, issuer, subject, cut_at, state="external"):
    """That person of KronIAM is this actor. Sessions from before `cut_at` are not valid."""
    values = {"issuer": issuer, "subject": subject, "state": state, "cut_at": cut_at}
    with s.bind(engine).begin() as conn:
        if not conn.execute(links.update().where(links.c.actor_id == actor).values(**values)).rowcount:
            conn.execute(links.insert().values(actor_id=actor, generation=1, **values))


class StoreTests(PostgresCase):
    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{s.SCHEMA}" CASCADE'))

    def row(self, table, key):
        with self.engine.connect() as conn:
            return dict(conn.execute(select(table).where(table.c.id == key)).mappings().one())

    def test_it_lives_in_its_own_schema_and_never_crosses_companies(self):
        before = set(inspect(self.engine).get_table_names())
        fill(self.engine, sample())
        self.assertEqual(set(inspect(self.engine).get_table_names()), before)
        tables = {table.name for table in s.metadata.tables.values()}
        self.assertEqual(set(inspect(self.engine).get_table_names(schema=s.SCHEMA)), tables)
        # The database itself refuses the role of another company.
        with self.assertRaises(IntegrityError), self.engine.begin() as conn:
            conn.execute(s.membership_roles.update().where(s.membership_roles.c.tenant_id == 1).values(role_id=2))
        for table, change in ((s.membership_roles, {"role_id": 2}), (s.memberships, {"user_id": 404})):
            old = self.row(table, 1)
            with self.subTest(table.name), self.assertRaises(SnapshotError), self.engine.begin() as conn:
                w.write(conn, {(table, 1): (old, {**old, **change})})
            self.assertEqual(self.row(table, 1), old)

    def test_migrations_repeat_and_refuse_newer_stores(self):
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(set(pool.map(migrations.migrate, [self.engine] * 4)), {migrations.VERSION})
        fill(self.engine, sample())
        self.assertEqual(migrations.migrate(self.engine), migrations.VERSION)
        self.assertEqual(self.row(s.tenants, 1)["slug"], "lab-1")
        with self.engine.begin() as conn:
            conn.execute(migrations.schema_version.insert().values(version=99, applied_at=0))
        with self.assertRaises(SnapshotError):
            migrations.migrate(self.engine)

    def test_a_change_over_rows_that_moved_is_refused(self):
        fill(self.engine, sample())
        old = self.row(s.tenants, 1)
        # With microseconds, that have to come back as they were written.
        first = {**old, "name": "First", "updated_at": "2026-12-22T10:11:12.000340+00:00"}
        with self.engine.begin() as conn:
            w.write(conn, {(s.tenants, 1): (old, first)})
        self.assertEqual(self.row(s.tenants, 1), first)
        for stale in ((old, {**old, "name": "Second"}), (None, old), (old, None)):
            with self.subTest(stale=stale), self.assertRaises(SnapshotError), self.engine.begin() as conn:
                w.write(conn, {(s.tenants, 1): stale})
        self.assertEqual(self.row(s.tenants, 1), first)

    def test_a_failed_change_leaves_nothing_reserved(self):
        fill(self.engine, sample())
        with self.assertRaises(RuntimeError), changing(self.engine, "t:1") as change:
            change.set(s.tenants, change.row(s.tenants, s.tenants.c.id == 1), name="Never")
            raise RuntimeError
        self.assertEqual(self.row(s.tenants, 1)["name"], "Lab")
        with changing(self.engine, "t:1"):
            pass
        with self.engine.connect() as conn:
            for table in (w.changes, w.reservations):
                self.assertIsNone(conn.execute(select(table)).first())
