import json
import os
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from app.admin_pilot import app
from app.services import admin_migrations as migrations
from app.services import admin_snapshot as s
from app.services import admin_writer as writer
from app.services.admin_snapshot import SnapshotError, import_snapshot
from app.services.admin_writer import Pending, change, dispatch, lookup, settle
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from test_admin_snapshot import NOW, sample
from test_message_identity import PostgresCase


def active_sample():
    """Two active tenants with different owners, plus a spare person."""
    data = sample()
    data["actors"] = [
        {"id": key, "subject": str(key), "issuer": "kronflow-auth", "is_active": True} for key in (9, 10, 11)
    ]
    data["tenants"][1]["status"] = "active"
    for index, user in enumerate((9, 10)):
        data["memberships"][index].update(user_id=user, status="active", revoked_at=None)
        data["roles"][index]["code"] = "TENANT_OWNER"
        data["invitations"][index]["role_code"] = "TENANT_OWNER"
    return data


def row(data, table, key):
    return next(item for item in data[table] if item["id"] == key)


def edit(data, table, key, **fields):
    old = row(data, table, key)
    return {"table": table, "old": old, "new": {**old, **fields}}


def add(table, **new):
    return {"table": table, "old": None, "new": new}


def member(key, tenant, user):
    return add("memberships", id=key, tenant_id=tenant, user_id=user, status="active", invited_by_id=None,
               joined_at=None, revoked_at=None, created_at=NOW, updated_at=NOW)


def assign(key, tenant, membership, role):
    return add("membership_roles", id=key, tenant_id=tenant, membership_id=membership, role_id=role, created_at=NOW)


def new_id():
    return uuid4().hex


class StoreTests(PostgresCase):
    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{s.SCHEMA}" CASCADE'))
        self.db = self.engine
        with self.assertRaises(SnapshotError):
            migrations.require_current(self.db)
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(set(pool.map(migrations.migrate, [self.db] * 4)), {migrations.VERSION})
        self.data = active_sample()
        import_snapshot(self.db, json.dumps(self.data, sort_keys=True).encode())

    def activate(self):
        dispatch(self.db, "freeze", 0)
        self.data["tenants"][0]["plan"] = "pro"
        synced = dispatch(self.db, "sync", 1, snapshot=self.data)
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "activate", 2, expected="stale")
        return dispatch(self.db, "activate", 2, expected=synced["digest"])

    def apply(self, *items):
        key = new_id()
        result = change(self.db, key, list(items))
        settle(self.db, key, True)
        return result

    def digest(self):
        return dispatch(self.db, "compare")["digest"]

    def test_only_one_writer(self):
        with self.assertRaises(SnapshotError):
            change(self.db, new_id(), [edit(self.data, "tenants", 1, name="Early")])
        with self.assertRaises(SnapshotError):
            lookup(self.db, [1])
        self.activate()
        found = lookup(self.db, [1])
        self.assertEqual(found["plans"]["1"]["plan"], "pro")
        self.assertEqual(found["members"]["1"]["permissions"], ["crm.manage"])
        self.assertEqual(list(found["members"]), ["1"])
        with self.assertRaisesRegex(SnapshotError, "in use"):
            import_snapshot(self.db, json.dumps(self.data).encode())
        dispatch(self.db, "freeze", 3)
        with self.assertRaises(SnapshotError):
            change(self.db, new_id(), [edit(self.data, "tenants", 1, name="Late")])
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "sync", 4, snapshot=self.data)
        restored = dispatch(self.db, "rollback", 4, expected=self.digest())
        self.assertEqual(restored["mode"], "auth")

    def test_change_touches_only_named_rows_and_can_be_discarded(self):
        self.activate()
        before = self.digest()
        key = new_id()
        change(self.db, key, [edit(self.data, "tenants", 1, plan="starter", name="Other")])
        self.assertNotEqual(self.digest(), before)
        # Same tenant waits, another tenant does not, and the writer cannot move.
        for blocked in (
            lambda: change(self.db, new_id(), [edit(self.data, "roles", 1, name="x")]),
            lambda: lookup(self.db, [1]),
            lambda: dispatch(self.db, "freeze", 3),
        ):
            with self.assertRaises(Pending) as error:
                blocked()
            self.assertEqual(error.exception.ids, [key])
        self.assertIn("2", lookup(self.db, [2])["members"])
        other = new_id()
        change(self.db, other, [edit(self.data, "tenants", 2, name="Free")])
        settle(self.db, other, False)
        self.assertTrue(settle(self.db, key, False)["settled"])
        self.assertEqual(self.digest(), before)
        self.assertFalse(settle(self.db, key, True)["settled"])
        self.assertEqual(self.digest(), before)
        with self.db.connect() as conn:
            self.assertIsNone(conn.execute(select(writer.changes)).first())
            self.assertIsNone(conn.execute(select(writer.reservations)).first())

    def test_lost_update_and_replay_are_refused(self):
        self.activate()
        item = edit(self.data, "tenants", 1, name="First")
        self.apply(item)
        after = self.digest()
        for stale in (item, edit(self.data, "tenants", 1, name="Second"), member(1, 1, 11)):
            with self.assertRaises(SnapshotError):
                self.apply(stale)
        self.assertEqual(self.digest(), after)

    def test_every_active_tenant_keeps_an_owner(self):
        self.activate()
        before = self.digest()
        link = row(self.data, "membership_roles", 1)
        for items in (
            [edit(self.data, "memberships", 1, status="suspended")],
            [{"table": "membership_roles", "old": link, "new": None}],
            [edit(self.data, "actors", 9, is_active=False)],
        ):
            with self.subTest(table=items[0]["table"]), self.assertRaises(SnapshotError):
                self.apply(*items)
        self.assertEqual(self.digest(), before)
        # With a second owner, the first may go.
        self.apply(member(3, 1, 11), assign(3, 1, 3, 1))
        result = self.apply(edit(self.data, "actors", 9, is_active=False))
        self.assertEqual(result["lost"], [9])
        self.assertEqual(lookup(self.db, [1])["members"]["1"]["permissions"], [])

    def test_a_person_can_be_deleted_while_others_cite_them(self):
        self.activate()
        before = self.digest()
        gone = {"table": "actors", "old": row(self.data, "actors", 10), "new": None}
        with self.assertRaises(SnapshotError):
            self.apply(gone)
        self.assertEqual(self.digest(), before)
        spare = {"table": "actors", "old": row(self.data, "actors", 11), "new": None}
        self.apply(edit(self.data, "memberships", 1, invited_by_id=11))
        with self.assertRaises(SnapshotError):
            self.apply(spare)
        self.apply(spare, {"table": "memberships", "new": row(self.data, "memberships", 1),
                           "old": {**row(self.data, "memberships", 1), "invited_by_id": 11}})
        with self.db.connect() as conn:
            self.assertEqual(set(conn.scalars(select(s.actors.c.id))), {9, 10})

    def test_permission_losses_are_reported_exactly(self):
        self.activate()
        self.assertEqual(self.apply(member(3, 1, 11), assign(3, 1, 3, 1))["lost"], [])
        grant = {"table": "role_permissions", "old": row(self.data, "role_permissions", 1), "new": None}
        result = self.apply(grant)
        self.assertEqual(result["lost"], [9, 11])
        self.assertEqual(set(result["access"]["members"]), {"1", "3"})
        self.assertEqual(self.apply(edit(self.data, "tenants", 2, status="suspended"))["lost"], [10])

    def test_rows_cannot_change_tenant_person_or_history(self):
        self.activate()
        before = self.digest()
        for item in (
            edit(self.data, "memberships", 1, user_id=11),
            edit(self.data, "memberships", 1, tenant_id=2),
            edit(self.data, "invitations", 1, status="pending", revoked_at=None),
            edit(self.data, "permissions", 6, code="other.code"),
            edit(self.data, "tenants", 1, plan="imaginary"),
            edit(self.data, "actors", 9, subject="another"),
            {"table": "tenants", "old": None, "new": None},
            {"table": "writer", "old": None, "new": {"id": 2}},
            {"table": "tenants", "old": row(self.data, "tenants", 1), "new": {"id": 1}},
        ):
            with self.subTest(item=item["table"]), self.assertRaises(SnapshotError):
                self.apply(item)
        self.assertEqual(self.digest(), before)

    def test_migrations_repeat_and_refuse_newer_stores(self):
        self.assertEqual(migrations.migrate(self.db), migrations.VERSION)
        migrations.require_current(self.db)
        self.assertEqual(dispatch(self.db, "status")["revision"], 0)
        with self.db.connect() as conn:
            self.assertIsNotNone(conn.execute(select(s.tenants)).first())
        with self.db.begin() as conn:
            conn.execute(migrations.schema_version.insert().values(version=99, applied_at=0))
        for refused in (migrations.migrate, migrations.require_current):
            with self.assertRaises(SnapshotError):
                refused(self.db)

    def test_tenant_boundary_is_enforced_by_the_database(self):
        self.activate()
        with self.assertRaises(SnapshotError):
            self.apply(assign(3, 1, 1, 2))
        with self.assertRaises(SnapshotError):
            self.apply(member(3, 1, 404))
        columns = {c["name"]: str(c["type"]) for c in inspect(self.db).get_columns("tenants", schema=s.SCHEMA)}
        self.assertEqual(columns["created_at"], "TIMESTAMP")

    def test_instants_survive_with_microseconds(self):
        self.activate()
        stamp = "2026-12-22T10:11:12.000340+00:00"
        self.apply(edit(self.data, "tenants", 1, updated_at=stamp, purge_after=stamp))
        with self.db.connect() as conn:
            self.assertEqual(conn.scalar(select(s.tenants.c.purge_after).where(s.tenants.c.id == 1)), stamp)

    def test_two_owners_cannot_leave_at_once(self):
        self.activate()
        for _ in range(5):
            with self.subTest():
                data = deepcopy(self.data)
                items = [member(3, 1, 11), assign(3, 1, 3, 1)]
                self.apply(*items)
                data["memberships"].append(items[0]["new"])
                barrier = threading.Barrier(2)

                def leave(key):
                    barrier.wait()
                    for _ in range(50):
                        try:
                            self.apply(edit(data, "memberships", key, status="suspended"))
                            return True
                        except Pending:
                            time.sleep(0.01)
                        except SnapshotError:
                            return False
                    raise AssertionError("change never settled")

                with ThreadPoolExecutor(2) as pool:
                    self.assertEqual(sorted(pool.map(leave, (1, 3))), [False, True])
                with self.db.connect() as conn:
                    left = dict(conn.execute(select(s.memberships.c.id, s.memberships.c.status)).all())
                self.assertEqual(sorted((left[1], left[3])), ["active", "suspended"])
                # Back to the start for the next round.
                if left[1] == "suspended":
                    self.apply({"table": "memberships", "new": row(data, "memberships", 1),
                                "old": {**row(data, "memberships", 1), "status": "suspended"}})
                gone = {**items[0]["new"], "status": left[3]}
                self.apply({"table": "membership_roles", "old": items[1]["new"], "new": None},
                           {"table": "memberships", "old": gone, "new": None})

    def test_change_of_writer_waits_for_changes_in_flight(self):
        self.activate()
        started, release = threading.Event(), threading.Event()
        original = writer.write

        def slow(conn, edits):
            started.set()
            release.wait(10)
            original(conn, edits)

        with patch.object(writer, "write", slow), ThreadPoolExecutor(2) as pool:
            running = pool.submit(change, self.db, new_id(), [edit(self.data, "tenants", 1, name="Slow")])
            started.wait(10)
            freezing = pool.submit(dispatch, self.db, "freeze", 3)
            time.sleep(0.3)
            self.assertFalse(freezing.done())
            release.set()
            running.result(10)
            with self.assertRaises(Pending):
                freezing.result(10)
        self.assertEqual(dispatch(self.db, "status")["mode"], "product")


class PrivateProcessTests(unittest.TestCase):
    def test_private_transport(self):
        with patch.dict(os.environ, ADMIN_PILOT_INTERNAL_TOKEN="test-only"):
            client = TestClient(app)
            for token in ("", "other"):
                self.assertEqual(
                    client.post(
                        "/internal/admin/v1/status",
                        headers={"X-Internal-Token": token},
                        json={},
                    ).status_code,
                    401,
                )
            self.assertEqual(client.get("/openapi.json").status_code, 404)

    def test_revocation_required_in_pilot(self):
        from unittest.mock import Mock

        from app.core.config import Settings
        from app.core.security import is_jwt_revoked

        settings = Settings(
            _env_file=None,
            redis_url="",
            jwt_revocation_redis_url="",
            jwt_revocation_required=True,
        )
        claims = {"user_id": "12", "iat": 2000}
        self.assertTrue(is_jwt_revoked(claims, settings))
        client = Mock()
        client.mget.side_effect = ConnectionError
        self.assertTrue(is_jwt_revoked(claims, settings, redis_client=client))
