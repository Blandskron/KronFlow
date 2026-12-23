import json
import unittest

from app.services import admin_snapshot as s
from app.services.admin_migrations import migrate
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.exc import IntegrityError
from test_message_identity import PostgresCase

NOW = "2026-12-21T00:00:00+00:00"


def sample():
    doc = {
        "version": s.VERSION,
        "actors": [
            {"id": 9, "subject": "9", "issuer": "kronflow-auth", "is_active": False}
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


def dump(doc):
    return json.dumps(doc).encode()


def resume_test(case, engine):
    migrate(engine)
    raw = dump(sample())

    prefix = "product_admin." if engine.dialect.name == "postgresql" else "main."

    def interrupt(conn, cursor, statement, params, context, many):
        if (
            statement.startswith("INSERT INTO " + prefix + "roles")
            and context.compiled_parameters[0]["id"] == 2
        ):
            raise RuntimeError("simulated interruption")

    event.listen(engine, "before_cursor_execute", interrupt)
    try:
        with case.assertRaisesRegex(RuntimeError, "interruption"):
            s.import_snapshot(engine, raw)
    finally:
        event.remove(engine, "before_cursor_execute", interrupt)
    with engine.connect() as conn:
        case.assertEqual(conn.scalars(select(s.tenants.c.id)).all(), [1])
    report = s.import_snapshot(engine, raw)
    case.assertEqual(report, s.import_snapshot(engine, raw))
    case.assertEqual(report["inactive_actors"], 1)
    case.assertEqual(report["tenants"][2]["status"], "pending_purge")
    for counts in report["tenants"].values():
        case.assertEqual(counts["revoked"], 1)
        for target in s.SCOPED:
            case.assertEqual(counts[target.name], 1)
    with engine.connect() as conn:
        case.assertEqual(set(conn.scalars(select(s.memberships.c.id))), {1, 2})
        case.assertEqual(conn.scalars(select(s.actors.c.id)).all(), [9])


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.engine = s.bind(create_engine("sqlite://"))
        self.addCleanup(self.engine.dispose)
        migrate(self.engine)

    def test_resume(self):
        resume_test(self, self.engine)

    def test_invalid_before_writes(self):
        for section, change in (
            ("actors", {"password": "never"}),
            ("actors", {"issuer": "another"}),
            ("actors", {"id": True}),
            ("invitations", {"token_hash": "never"}),
            ("invitations", {"role_code": "missing"}),
            ("tenants", {"schema_name": "forbidden"}),
            ("tenants", {"slug": "lab-2"}),
            ("tenants", {"created_at": "2026-12-20T21:00:00-03:00"}),
            ("roles", {"id": 2}),
            ("role_permissions", {"permission_id": 99}),
            ("memberships", {"user_id": 99}),
            ("memberships", {"status": "active"}),
            ("membership_roles", {"role_id": 2}),
        ):
            with self.subTest(section=section, change=change):
                doc = sample()
                doc[section][0].update(change)
                with self.assertRaises(s.SnapshotError):
                    s.import_snapshot(self.engine, dump(doc))
        with self.engine.connect() as conn:
            for table in s.GLOBAL + s.SCOPED + (s.manifest,):
                self.assertIsNone(conn.execute(select(table)).first())

    def test_envelope(self):
        for invalid in (
            b'{"x":1,"x":2}',
            b"invalid",
            dump({**sample(), "version": "v2"}),
        ):
            with self.assertRaises(s.SnapshotError):
                s.import_snapshot(self.engine, invalid)

    def test_no_reactivation_or_overwrite(self):
        doc = sample()
        raw = dump(doc)
        s.import_snapshot(self.engine, raw)
        doc["actors"][0]["is_active"] = True
        with self.assertRaisesRegex(s.SnapshotError, "different snapshot"):
            s.import_snapshot(self.engine, dump(doc))
        with self.engine.begin() as conn:
            self.assertFalse(conn.scalar(select(s.actors.c.is_active)))
            conn.execute(s.roles.update().values(name="drift"))
        with self.assertRaisesRegex(s.SnapshotError, "drift"):
            s.import_snapshot(self.engine, raw)


class SnapshotPostgresTests(PostgresCase):
    def test_own_schema_only(self):
        before = set(inspect(self.engine).get_table_names())
        self.assertNotIn(s.SCHEMA, inspect(self.engine).get_schema_names())
        resume_test(self, self.engine)
        # A writer bypassing the parser must still not cross tenant boundaries.
        with self.assertRaises(IntegrityError), self.engine.begin() as conn:
            conn.execute(
                s.membership_roles.update()
                .where(s.membership_roles.c.tenant_id == 1)
                .values(role_id=2)
            )
        self.assertEqual(
            set(inspect(self.engine).get_table_names()), before
        )
        self.assertEqual(
            set(inspect(self.engine).get_table_names(schema=s.SCHEMA)),
            {table.name for table in s.metadata.tables.values()},
        )
