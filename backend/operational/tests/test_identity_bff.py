"""Session context for the BFF, and the shared contract with its service (`backend/bff`), which has its own tests."""

import ast
import re
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

from app.api.internal import identity as route
from app.api.internal.identity import store
from app.core.config import get_settings
from app.core.external_identity import CHANNEL, CHANNEL_HEADER, SIGN_IN_HEADER
from app.main import app
from app.services import identity_authority as identity
from app.services.admin_snapshot import SnapshotError, actors, memberships
from app.services.identity_authority import external_session
from test_external_identity import ISSUER, SUBJECT, IdentityCase

BACKEND = Path(__file__).resolve().parents[2]


class SharedContractTests(unittest.TestCase):
    """Both call the few addresses of the configuration the same way: only the names differ."""

    RENAMED = {
        "_opener": "opener", "_TRANSPORT_ERRORS": "TRANSPORT_ERRORS", "_NoRedirect": "NoRedirect",
        "_BEARER_TOKEN": "BEARER_TOKEN",
    }

    def definitions(self, path):
        source = (BACKEND / path).read_text(encoding="utf-8")
        for old, new in self.RENAMED.items():
            source = re.sub(rf"(?<!\w){re.escape(old)}(?!\w)", new, source)
        return {
            getattr(node, "name", None) or ast.unparse(node.targets[0]): ast.dump(node)
            for node in ast.parse(source).body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Assign))
        }

    def test_the_transport_is_the_one_of_the_apis(self):
        profile, own = self.definitions("operational/app/core/external_identity.py"), self.definitions("bff/app/transport.py")
        for name in ("NoRedirect", "opener", "BEARER_TOKEN", "TRANSPORT_ERRORS", "is_trusted_address", "_PRIVATE_HOST", "MAX_RESPONSE_BYTES"):
            self.assertEqual(profile[name], own[name], name)
        # The mark that the BFF writes is the one that the APIs read.
        source = (BACKEND / "bff/app/main.py").read_text(encoding="utf-8")
        self.assertIn('CHANNEL = {"X-KronFlow-Identity": "kroniam"}', source)
        self.assertEqual((CHANNEL_HEADER, CHANNEL), ("x-kronflow-identity", "kroniam"))
        # The same signed message on both sides.
        self.assertIn('f"kronflow-sign-in {hashlib.sha256(access.encode()).hexdigest()} {level} {at}"', source)
        checked = (BACKEND / "operational/app/services/identity_authority.py").read_text(encoding="utf-8")
        self.assertIn('f"kronflow-sign-in {token_digest} {level} {at}"', checked)
        self.assertIn(f'"{SIGN_IN_HEADER}": '.lower(), source.lower())


class DeploymentTests(unittest.TestCase):
    def test_the_bff_is_always_there_and_has_no_database(self):
        root = BACKEND.parent
        service = (root / "deploy/compose/bff.yml").read_text(encoding="utf8")
        self.assertNotRegex(service, r"profiles|postgres|DATABASE")
        # The CRM calls nothing else.
        config = (root / "frontend/app/src/app/core/config/api.config.ts").read_text(encoding="utf8")
        self.assertIn("BFF_BASE_URL = '/bff';", config)
        self.assertEqual(config.count("API_BASE_URL = `${BFF_BASE_URL}/"), 2)


class ContextTests(IdentityCase):
    def test_session_context_lists_only_active_tenants(self):
        actor = self.data["actors"][0]["id"]
        now = time.time()
        # Unknown: they may create a company or accept an invitation.
        self.assertEqual(external_session(self.db, ISSUER, SUBJECT, now), {"actor_id": None, "tenants": []})
        identity.transition(self.db, actor, "linking", 0, ISSUER, SUBJECT, now=now - 20)
        identity.transition(self.db, actor, "external", 1, now=now - 10)
        found = external_session(self.db, ISSUER, SUBJECT, now)
        self.assertEqual([t["tenant_id"] for t in found["tenants"]], [self.data["memberships"][0]["tenant_id"]])
        self.assertEqual(found["tenants"][0]["roles"], ["TENANT_OWNER"])
        one = identity.external_context(self.db, ISSUER, SUBJECT, found["tenants"][0]["tenant_id"], now)
        self.assertEqual(one["permissions"], found["tenants"][0]["permissions"])
        self.assertEqual((one["second_factor_required"], found["tenants"][0]["second_factor_required"]), (False, False))
        with self.assertRaises(identity.Denied):
            external_session(self.db, ISSUER, SUBJECT, now - 10)

    def linked(self):
        actor, now = self.data["actors"][0]["id"], time.time()
        identity.transition(self.db, actor, "linking", 0, ISSUER, SUBJECT, now=now - 20)
        with self.assertRaises(identity.Denied):
            external_session(self.db, ISSUER, SUBJECT, now)
        identity.transition(self.db, actor, "external", 1, now=now - 10)
        return actor, now

    def test_only_who_nobody_suspended_has_a_session_without_companies(self):
        actor, now = self.linked()
        for state, allowed in (("suspended", False), ("removed", True)):
            with self.subTest(state), self.db.begin() as conn:
                conn.execute(update(memberships).where(memberships.c.user_id == actor).values(status=state))
            if allowed:
                self.assertEqual(external_session(self.db, ISSUER, SUBJECT, now), {"actor_id": actor, "tenants": []})
            else:
                with self.assertRaises(identity.Denied):
                    external_session(self.db, ISSUER, SUBJECT, now)
        with self.db.begin() as conn:
            conn.execute(update(actors).where(actors.c.id == actor).values(is_active=False))
        with self.assertRaises(identity.Denied):
            external_session(self.db, ISSUER, SUBJECT, now)


class RouteTests(IdentityCase):
    """What Operational answers to the BFF, with the credential of the BFF only."""

    def setUp(self):
        super().setUp()
        settings = SimpleNamespace(internal_token="auth-example", agent_caller_token="agent-example", mail_caller_token="mail-example",
                                   bff_caller_token="bff-example", operator_token="operator-example", baileys_internal_token="baileys-example")
        app.dependency_overrides[get_settings] = lambda: settings
        self.addCleanup(app.dependency_overrides.clear)
        # The real one, over the engine that each test gives.
        real = patch.object(route, "store", store)
        real.start()
        self.addCleanup(real.stop)
        store.cache_clear()
        self.addCleanup(store.cache_clear)
        self.client = TestClient(app, raise_server_exceptions=False)

    def ask(self, token="bff-example", **changes):
        body = {"issuer": ISSUER, "subject": SUBJECT, "issued_at": time.time(), **changes}
        return self.client.post("/internal/identity/v1/session", json=body, headers={"X-Internal-Token": token})

    NOBODY = {"actor_id": None, "tenants": [], "administrator": False, "avatar_url": ""}

    def test_only_the_bff_asks(self):
        with patch.object(route, "engine", self.db):
            for token in ("", "auth-example", "agent-example", "operator-example"):
                self.assertIn(self.ask(token).status_code, (401, 403, 422))
            self.assertEqual(self.ask().json()["data"], self.NOBODY)
            self.assertEqual(self.ask(tenant_id=1).status_code, 422)

    def test_the_context_is_only_for_the_other_api(self):
        body = {"issuer": ISSUER, "subject": SUBJECT, "issued_at": time.time(), "tenant_id": 1}
        with patch.object(route, "engine", self.db):
            for path, sent in (("context", body), ("auth", {"actor_id": 9})):
                for token, status in (("", 401), ("bff-example", 403), ("auth-example", 403), ("operator-example", 403)):
                    answer = self.client.post(f"/internal/identity/v1/{path}", json=sent, headers={"X-Internal-Token": token})
                    self.assertEqual(answer.status_code, status, (path, token))
            headers = {"X-Internal-Token": "agent-example"}
            self.assertEqual(self.client.post("/internal/identity/v1/context", json=body, headers=headers).status_code, 403)
            self.assertEqual(self.client.post("/internal/identity/v1/auth", json={"actor_id": 9}, headers=headers).json()["data"], {"authority": "auth"})
            identity.transition(self.db, 9, "linking", 0, ISSUER, SUBJECT)
            identity.transition(self.db, 9, "external", 1, now=time.time() - 60)
            found = self.client.post("/internal/identity/v1/context", json=body, headers=headers).json()["data"]
            self.assertEqual((found["actor_id"], found["tenant_id"], found["second_factor_at"]), (9, 1, None))
            self.assertEqual(self.client.post("/internal/identity/v1/auth", json={"actor_id": 9}, headers=headers).status_code, 403)

    def test_denied_and_unavailable_are_different(self):
        with patch.object(route, "engine", self.db):
            for error, status in ((identity.Denied(), 403), (SnapshotError("x"), 503), (OperationalError("a", {}, Exception()), 503)):
                with patch.object(route, "session_of", side_effect=error):
                    self.assertEqual(self.ask().status_code, status)

    def test_the_tables_are_created_on_the_first_question_and_a_failure_is_not_remembered(self):
        empty = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(empty.dispose)
        with patch.object(route, "engine", empty):
            with patch.object(route, "migrate", side_effect=OperationalError("a", {}, Exception())):
                self.assertEqual(self.ask().status_code, 503)
            self.assertEqual(self.ask().json()["data"], self.NOBODY)


if __name__ == "__main__":
    unittest.main()
