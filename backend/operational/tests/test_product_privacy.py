from datetime import UTC, datetime, timedelta
from unittest import TestCase
import hashlib

from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.api.internal.product_privacy import execute, Audit, Profile, privacy
from app.core.config import Settings
from test_message_identity import PostgresCase


class BoundaryTests(TestCase):
    def test_independent_credential(self):
        for token in ("", "wrong", "internal"):
            settings = Settings(
                _env_file=None,
                internal_token="internal",
                product_privacy_token="privacy",
            )
            with self.assertRaises(HTTPException) as denied:
                privacy("erasures", {}, None, token, None, settings)
            self.assertEqual(denied.exception.status_code, 403)


class PrivacyTests(PostgresCase):
    def call(self, action, **data):
        with sessionmaker(self.engine).begin() as db:
            return execute(db, action, data)

    def test_revision_integrity_and_replay(self):
        fields = dict(display_name="Pilot", timezone="UTC", locale="es-CL", phone="")
        item = dict(user_id=71, revision=0, fields=fields)
        with self.assertRaises(HTTPException):
            self.call("write", **item, avatar="", avatar_digest="bad")
        self.assertEqual(
            self.call("write", **item)["profile"]["avatar_digest"],
            hashlib.sha256(b"").hexdigest(),
        )
        with self.assertRaises(HTTPException):
            self.call("write", **item)
        with self.assertRaises(HTTPException):
            self.call("write", user_id=71, revision=1, fields={"mfa_enabled": False})
        with sessionmaker(self.engine).begin() as db:
            db.get(Profile, 71).avatar = b"corrupt"
        with self.assertRaises(HTTPException):
            self.call("read", user_id=71)
        for _ in range(2):
            self.call("erase", user_id=71)
        with self.assertRaises(HTTPException) as blocked:
            self.call("write", **item)
        self.assertEqual(blocked.exception.status_code, 410)

    def test_tenant_and_subject_scope(self):
        event = dict(
            id=3,
            event="role_changed",
            tenant_id=7,
            user_id=12,
            created_at=datetime.now(UTC).isoformat(),
            details={"role_id": 1, "email": "private@example.com"},
        )
        with self.assertRaises(HTTPException):
            self.call("audit", tenant_id=8, events=[event])
        for _ in range(2):
            rows = self.call("audit", tenant_id=7, events=[event])["events"]
            self.assertEqual(rows[0]["metadata"], {"role_id": 1})
        self.assertFalse(self.call("export", user_id=13)["events"])
        self.assertEqual(len(self.call("export", user_id=12)["events"]), 1)
        self.call("erase", user_id=12)
        replay = self.call("audit", tenant_id=7, events=[event])["events"][0]
        self.assertIsNone(replay["user"])
        self.assertEqual(replay["metadata"], {})
        with sessionmaker(self.engine).begin() as db:
            db.get(Audit, 3).created_at = datetime.now(UTC) - timedelta(days=366)
        self.assertEqual(self.call("retain")["deleted"], 1)
