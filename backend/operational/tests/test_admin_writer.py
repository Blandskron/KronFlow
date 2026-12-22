import json
import os
import unittest
from unittest.mock import patch

from app.admin_pilot import app
from app.services.admin_snapshot import SnapshotError, import_snapshot
from app.services.admin_writer import dispatch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from test_admin_snapshot import sample


class AdminWriterTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine("sqlite://")
        self.addCleanup(self.db.dispose)
        self.data = sample()
        self.data["actors"][0]["is_active"] = True
        self.data["memberships"][0].update(status="active", revoked_at=None)
        self.data["roles"][0]["code"] = "TENANT_OWNER"
        self.data["invitations"][0]["role_code"] = "TENANT_OWNER"
        import_snapshot(self.db, json.dumps(self.data, sort_keys=True).encode())

    def activate(self):
        dispatch(self.db, "freeze", 0)
        self.data["tenants"][0]["plan"] = "pro"
        synced = dispatch(self.db, "sync", 1, snapshot=self.data)
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "activate", 2, expected="stale")
        return dispatch(self.db, "activate", 2, expected=synced["digest"])

    def test_single_writer_and_recovery(self):
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "prepare", 0, snapshot=self.data)
        active = self.activate()
        self.assertEqual(active["access"]["plans"]["1"]["plan"], "pro")
        self.assertEqual(
            active["access"]["members"]["1"]["permissions"], ["crm.manage"]
        )
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "prepare", 1, snapshot=self.data)
        self.data["tenants"][0]["plan"] = "starter"
        dispatch(self.db, "prepare", 3, snapshot=self.data)
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "freeze", 4)
        self.data["tenants"][0]["plan"] = "enterprise"
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "settle", 4, snapshot=self.data)
        self.data["tenants"][0]["plan"] = "pro"
        reverted = dispatch(self.db, "settle", 4, snapshot=self.data)
        self.assertEqual(reverted["digest"], active["digest"])
        self.data["tenants"][0]["plan"] = "starter"
        dispatch(self.db, "prepare", 5, snapshot=self.data)
        dispatch(self.db, "settle", 6, snapshot=self.data)
        frozen = dispatch(self.db, "freeze", 7)
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "sync", 8, snapshot=self.data)
        restored = dispatch(self.db, "rollback", 8, expected=frozen["digest"])
        self.assertEqual(restored["mode"], "auth")
        self.assertEqual(restored["access"]["plans"]["1"]["plan"], "starter")

    def test_last_owner_and_invitation_replay(self):
        self.activate()
        self.data["memberships"][0]["status"] = "suspended"
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "prepare", 3, snapshot=self.data)
        self.data["memberships"][0]["status"] = "active"
        self.data["invitations"][0]["status"] = "pending"
        with self.assertRaises(SnapshotError):
            dispatch(self.db, "prepare", 3, snapshot=self.data)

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
