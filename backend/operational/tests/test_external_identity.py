"""Task 22: validation by profile, common context and a single authority per actor."""

import hashlib
import hmac
import importlib
import json
import os
import pkgutil
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app import admin_pilot
from app.api.internal import identity as route
from app.core import external_identity as profile
from app.core.config import Settings
from app.core.security import RECENT_SECOND_FACTOR_SECONDS, get_current_principal, require_critical_permission
from app.services import identity_authority as identity
from app.services.admin_migrations import migrate
from app.services.admin_snapshot import SnapshotError, import_snapshot
from app.services.admin_writer import dispatch
from test_admin_snapshot import sample

ISSUER = "https://id.example.test"
SUBJECT = "00000000-0000-4000-8000-000000000009"
RESOURCE = "https://operational.example.test"
ORGANIZATION = "00000000-0000-4000-8000-0000000000aa"
OPAQUE = "synthetic-opaque-access-token"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
).decode()


def configuration(**changes):
    values = dict(
        _env_file=None,
        jwt_public_key=PUBLIC,
        jwt_revocation_required=True,
        internal_token="internal-example",
        external_identity_enabled=True,
        external_identity_issuer=ISSUER,
        external_identity_introspection_url=ISSUER + "/oauth/introspect",
        external_identity_resource=RESOURCE,
        external_identity_organization=ORGANIZATION,
        external_identity_client_id="operational-example",
        external_identity_client_secret="client-example",
        bff_caller_token="bff-example bff-previous",
    )
    return Settings(**{**values, **changes})


def signed(level="2", at=None, token=OPAQUE, key="bff-example"):
    """What the BFF says about the sign-in."""
    at = int(time.time()) - 5 if at is None else at
    message = f"kronflow-sign-in {hashlib.sha256(token.encode()).hexdigest()} {level} {at}"
    return f"{level} {at} {hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()}"


def request(*tenants, channel=("kroniam",), proofs=()):
    headers = [(b"x-tenant-id", value.encode()) for value in tenants]
    headers += [(b"x-kronflow-identity", value.encode()) for value in channel]
    headers += [(b"x-kronflow-sign-in", value.encode()) for value in proofs]
    return Request({"type": "http", "method": "GET", "path": "/api/v1/leads", "headers": headers})


class IdentityCase(unittest.TestCase):
    def setUp(self):
        self.db = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        self.addCleanup(self.db.dispose)
        self.data = sample()
        self.data["actors"][0]["is_active"] = True
        self.data["memberships"][0].update(status="active", revoked_at=None)
        self.data["roles"][0]["code"] = "TENANT_OWNER"
        self.data["invitations"][0]["role_code"] = "TENANT_OWNER"
        self.db = identity.s.bind(self.db)
        migrate(self.db)
        import_snapshot(self.db, json.dumps(self.data, sort_keys=True).encode())
        dispatch(self.db, "freeze", 0)
        state = dispatch(self.db, "compare")
        dispatch(self.db, "activate", 1, expected=state["digest"])

        self.settings = configuration()
        self.claims = {
            "active": True, "iss": ISSUER, "sub": SUBJECT, "aud": [RESOURCE],
            "client_id": "browser-example", "exp": int(time.time()) + 600,
            # The provider's own roles must never grant access here.
            "organization": ORGANIZATION, "roles": ["TENANT_OWNER", "admin"],
        }
        self.provider = (200, self.claims)
        self.calls = []

        def transport(url, data, headers):
            self.calls.append(url)
            if isinstance(self.provider, Exception):
                raise self.provider
            return self.provider

        def store():
            if self.store_down:
                raise OperationalError("a", {}, Exception())
            return self.db

        self.store_down = False
        redis = type("Redis", (), {"mget": lambda _, keys: [None] * len(keys)})()
        for target in (
            patch.object(profile, "_post", transport),
            # As `main` leaves it: Operational answers by itself, without a request.
            patch.object(profile, "authority", route.answer),
            patch.object(route, "store", store),
            patch("app.core.security._get_revocation_redis", lambda url: redis),
        ):
            target.start()
            self.addCleanup(target.stop)

    def cut(self, now=None):
        identity.transition(self.db, 9, "linking", 0, ISSUER, SUBJECT)
        return identity.transition(self.db, 9, "external", 1, now=time.time() - 60 if now is None else now)

    def external(self, *tenants, token=OPAQUE, proofs=None):
        proofs = (signed(token=token),) if proofs is None else proofs
        return get_current_principal(request(*(tenants or ("1",)), proofs=proofs), f"Bearer {token}", self.settings)

    def auth(self, key=KEY, **changes):
        now = int(time.time())
        claims = {
            "user_id": "9", "tenant_id": "1", "jti": "example", "iat": now, "exp": now + 60,
            "iss": "kronflow-auth", "aud": "kronflow", "token_type": "access", "permissions": ["crm.manage"],
        }
        token = jwt.encode({**claims, **changes}, key, algorithm="RS256")
        return get_current_principal(request(channel=()), f"Bearer {token}", self.settings)

    def denied(self, code, operation, *args, **kwargs):
        with self.assertRaises(HTTPException) as error:
            operation(*args, **kwargs)
        self.assertEqual(error.exception.status_code, code)


class ExternalProfileTests(IdentityCase):
    def test_product_context_ignores_provider_roles(self):
        self.cut()
        principal = self.external()
        self.assertEqual((principal.user_id, principal.tenant_id, principal.membership_id), ("9", 1, "1"))
        self.assertEqual(principal.permissions, ["crm.manage"])
        self.assertEqual(principal.roles, ["TENANT_OWNER"])
        self.assertEqual(principal.subscription["plan"], "free")
        self.assertEqual(set(principal.raw_claims), {"iss", "sub", "exp", "second_factor_at"})

    def test_invalid_introspection_is_401_before_context(self):
        self.cut()
        now = int(time.time())
        for change in (
            {"active": False}, {"iss": "https://other.example.test"},
            {"aud": ["https://agent.example.test"]}, {"aud": []}, {"aud": None}, {"aud": RESOURCE + "/"},
            {"sub": ""}, {"sub": 9}, {"exp": now - 1}, {"exp": None}, {"exp": True}, {"exp": now + 3600},
        ):
            with self.subTest(change=change):
                self.provider = (200, {**self.claims, **change})
                self.calls.clear()
                self.denied(401, self.external)
                self.assertEqual(self.calls, [ISSUER + "/oauth/introspect"])

    def test_another_organization_is_403_before_context(self):
        self.cut()
        for organization in ("00000000-0000-4000-8000-0000000000bb", "", None, [ORGANIZATION], ORGANIZATION.upper()):
            with self.subTest(organization=organization), patch.object(route, "context") as context:
                self.provider = (200, {**self.claims, "organization": organization})
                self.denied(403, self.external)
                context.assert_not_called()
        # KronIAM makes the tokens of a suspended organization inactive.
        self.provider = (200, {**self.claims, "active": False})
        self.denied(401, self.external)

    def test_provider_outage_and_malformed_answers_are_503(self):
        self.cut()
        for answer in (
            TimeoutError(), ConnectionRefusedError(), ValueError(), (503, None), (429, None), (401, None), (302, None),
            (200, []), (200, None), (200, {}), (200, {**self.claims, "active": "true"}), (200, {**self.claims, "active": 1}),
        ):
            with self.subTest(answer=answer):
                self.provider = answer
                self.calls.clear()
                self.denied(503, self.external)
                self.assertEqual(self.calls, [ISSUER + "/oauth/introspect"])

    def test_the_channel_chooses_the_issuer_and_the_shape_of_the_token_does_not(self):
        self.cut()
        # Three parts, like a JWT: KronIAM may change the shape of its tokens.
        self.assertEqual(self.external(token="synthetic.token.with-three-parts").user_id, "9")
        self.calls.clear()
        for channel in ((), ("auth",), ("kroniam", "kroniam"), ("",)):
            with self.subTest(channel=channel):
                self.denied(401, get_current_principal, request("1", channel=channel), f"Bearer {OPAQUE}", self.settings)
        self.assertEqual(self.calls, [])

    def test_malformed_token_never_reaches_the_provider(self):
        for token in ("short", "a" * 4097, "bad token with spaces", "token&client_id=other"):
            self.denied(401, self.external, token=token)
        self.assertEqual(self.calls, [])

    def test_tenant_selection_is_never_authorization(self):
        self.cut()
        for tenants in (("2",), ("999",), ("0",), ("-1",), ("1 OR 1=1",), ("tenant_lab",), ("1", "2")):
            with self.subTest(tenants=tenants):
                self.denied(403, self.external, *tenants)
        self.denied(403, get_current_principal, request(), f"Bearer {OPAQUE}", self.settings)

    def test_suspension_applies_to_the_next_request(self):
        self.cut()
        self.external()
        shadow = identity.s
        for table, key, change in (
            (shadow.actors, 9, {"is_active": False}),
            (shadow.memberships, 1, {"status": "suspended"}),
            (shadow.tenants, 1, {"status": "suspended"}),
        ):
            with self.subTest(table=table.name):
                with self.db.begin() as conn:
                    before = {k: conn.execute(table.select().where(table.c.id == key)).mappings().one()[k] for k in change}
                    conn.execute(table.update().where(table.c.id == key).values(**change))
                self.denied(403, self.external)
                with self.db.begin() as conn:
                    conn.execute(table.update().where(table.c.id == key).values(**before))
                self.external()

    def test_unlinked_is_403_and_an_unavailable_context_is_503(self):
        self.denied(403, self.external)
        identity.transition(self.db, 9, "linking", 0, ISSUER, SUBJECT)
        self.denied(403, self.external)
        identity.transition(self.db, 9, "external", 1, now=time.time() - 60)
        self.store_down = True
        self.denied(503, self.external)
        self.store_down = False
        dispatch(self.db, "freeze", 2)
        self.denied(503, self.external)

    def test_disabled_profile_rejects_opaque_tokens_without_requests(self):
        self.cut()
        self.settings = Settings(_env_file=None, jwt_public_key=PUBLIC)
        self.denied(401, self.external)
        self.assertEqual(self.auth().tenant_id, 1)
        self.assertEqual(self.calls, [])


class SecondFactorTests(IdentityCase):
    """KronIAM does not tell the APIs how the person signed in: only the BFF can, with a signature."""

    def privileged(self, code):
        with self.db.begin() as conn:
            conn.execute(identity.s.permissions.update().where(identity.s.permissions.c.id == 6).values(code=code))

    def test_no_invalid_proof_is_a_second_factor(self):
        now = int(time.time())
        good = signed()
        proofs = {
            "none": (), "empty": ("",), "one factor": (signed("1"),), "without level": (signed(""),), "unknown level": (signed("3"),),
            "another token": (signed(token="synthetic-opaque-access-other"),), "another key": (signed(key="context-example"),),
            "without key": (signed(key=""),), "future": (signed(at=now + 3600),), "twice": (good, good),
            "raised": (good.replace("2 ", "1 ", 1),), "changed": (signed("1").replace("1 ", "2 ", 1),), "only a level": ("2",),
            "longer": (good + "0" * 300,),
        }
        self.cut()
        for code, required in (("members.manage", True), ("crm.manage", False)):
            self.privileged(code)
            for name, proof in proofs.items():
                with self.subTest(permission=code, proof=name):
                    if required:
                        self.denied(403, self.external, proofs=proof)
                    else:
                        self.assertIsNone(self.external(proofs=proof).raw_claims["second_factor_at"])
            for proof in (good, signed(key="bff-previous")):
                self.assertIsInstance(self.external(proofs=(proof,)).raw_claims["second_factor_at"], int)

    def test_without_the_credential_of_the_bff_nobody_has_it(self):
        self.cut()
        self.privileged("tenants.manage")
        self.settings = configuration(bff_caller_token="")
        self.denied(403, self.external)
        self.denied(403, self.external, proofs=(signed(key=""),))

    def test_an_authority_that_does_not_answer_it_denies(self):
        self.cut()
        with patch.object(identity, "external_context", lambda *_: {"tenant_id": 1}):
            self.denied(403, self.external, proofs=())

    def test_a_critical_action_also_needs_it_recent_whatever_the_role(self):
        critical = require_critical_permission("crm.manage")
        # Auth keeps its rules until it is removed.
        self.assertEqual(critical(self.auth()).user_id, "9")
        self.cut()
        now = int(time.time())
        for proofs, allowed in (
            ((signed(),), True), ((signed(at=now - RECENT_SECOND_FACTOR_SECONDS + 30),), True),
            ((signed(at=now - RECENT_SECOND_FACTOR_SECONDS - 1),), False), ((signed("1"),), False), ((), False),
        ):
            principal = self.external(proofs=proofs)
            if allowed:
                self.assertIs(critical(principal), principal)
            else:
                self.denied(403, critical, principal)

    def test_the_critical_actions_are_a_closed_list(self):
        import app.api.v1 as public

        def critical(dependant):
            return any("require_critical_permission" in getattr(d.call, "__qualname__", "") or critical(d) for d in dependant.dependencies)

        modules = [importlib.import_module(f"{public.__name__}.{module.name}") for module in pkgutil.iter_modules(public.__path__)]
        routes = [route for module in modules if hasattr(module, "router") for route in module.router.routes]
        found = {(min(r.methods), r.path.rsplit("/v1", 1)[-1]) for r in routes if critical(r.dependant)}
        self.assertEqual(found, {
            ("POST", "/operational/privacy-cases/{case_id}/export"), ("POST", "/operational/privacy-cases/{case_id}/erase"),
            ("POST", "/operational/retention/sweep"), ("PUT", "/operational/retention-policy"),
            ("PATCH", "/company/members/{membership_id}"), ("DELETE", "/company/members/{membership_id}"),
            ("POST", "/company/invitations"), ("POST", "/company/invitations/{invitation_id}/approve"),
            ("POST", "/company/invitations/{invitation_id}/revoke"),
        })


class SingleAuthorityTests(IdentityCase):
    def test_auth_tokens_keep_their_contract_during_the_pilot(self):
        self.assertEqual(self.auth().permissions, ["crm.manage"])
        self.assertEqual(self.auth(iss="flowkron-auth-service", aud="flowkron").tenant_id, 1)
        identity.transition(self.db, 9, "linking", 0, ISSUER, SUBJECT)
        self.assertEqual(self.auth().tenant_id, 1)

    def test_invalid_auth_tokens_do_not_fall_back(self):
        self.cut()
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.denied(401, self.auth, key=other)
        for change in ({"aud": RESOURCE}, {"iss": ISSUER}, {"token_type": "refresh"}, {"exp": 1}):
            self.denied(401, self.auth, **change)
        self.assertEqual(self.calls, [])

    def test_redis_outage_denies_auth_tokens(self):
        with patch("app.core.security._get_revocation_redis", lambda url: None):
            self.denied(401, self.auth)

    def test_authority_outage_denies_auth_tokens(self):
        self.store_down = True
        self.denied(503, self.auth)

    def test_cut_and_rollback_never_revive_tokens(self):
        now = time.time()
        self.cut(now - 30)
        self.external()
        self.denied(401, self.auth)
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 9, "legacy", 2)
        identity.transition(self.db, 9, "blocked", 2, now=now - 20)
        self.denied(403, self.external)
        self.denied(401, self.auth)
        identity.transition(self.db, 9, "legacy", 3, now=now - 10)
        self.denied(403, self.external)
        self.denied(401, self.auth, iat=int(now) - 40)
        self.assertEqual(self.auth().tenant_id, 1)
        # A second cut also rejects external tokens issued before it.
        identity.transition(self.db, 9, "linking", 4, ISSUER, SUBJECT)
        identity.transition(self.db, 9, "external", 5, now=now + 5)
        self.denied(403, self.external)

    def test_transitions_are_compare_and_set_and_links_are_unique(self):
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 9, "external", 0)
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 9, "linking", 0, "kronflow-auth", "9")
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 404, "linking", 0, ISSUER, SUBJECT)
        identity.transition(self.db, 9, "linking", 0, ISSUER, SUBJECT)
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 9, "external", 0)
        with self.db.begin() as conn:
            conn.execute(identity.s.actors.insert().values(id=10, issuer="kronflow-auth", subject="10", is_active=True))
        with self.assertRaises(SnapshotError):
            identity.transition(self.db, 10, "linking", 0, ISSUER, SUBJECT)
        identity.transition(self.db, 9, "legacy", 1)
        self.assertEqual(identity.transition(self.db, 10, "linking", 0, ISSUER, SUBJECT), 1)

    def test_private_transport_requires_its_own_credential(self):
        client, url, headers = TestClient(admin_pilot.app), "/internal/identity/v1/auth", {"X-Internal-Token": "pilot-example"}
        with patch.dict(os.environ, ADMIN_PILOT_INTERNAL_TOKEN="pilot-example"), patch.object(admin_pilot, "staging_engine", lambda: self.db):
            self.assertEqual(client.post(url, json={"actor_id": 9}).status_code, 401)
            self.assertEqual(client.post(url, json={"actor_id": 9, "state": "external"}, headers=headers).status_code, 422)
            self.assertEqual(client.post(url, json={"actor_id": 9}, headers=headers).json(), {"authority": "auth"})
            self.cut()
            self.assertEqual(client.post(url, json={"actor_id": 9}, headers=headers).status_code, 403)


class TransportTests(unittest.TestCase):
    """The real client against a provider that answers badly."""

    ANSWERS = {
        "/good": b'{"active": false}', "/truncated": b'{"active": tr', "/html": b"<html>", "/empty": b"",
        "/long": b" " * (profile.MAX_RESPONSE_BYTES + 1),
    }

    @classmethod
    def setUpClass(cls):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = cls.ANSWERS.get(self.path, b"{}")
                self.send_response(302 if self.path == "/redirect" else 200)
                self.send_header("Location", "/good")
                self.send_header("Content-Length", str(len(body) + (self.path == "/truncated") * 50))
                self.end_headers()
                try:
                    if self.path == "/slow":
                        # A byte at a time, so that no single read reaches the timeout.
                        for _ in range(60):
                            self.wfile.write(b" ")
                            time.sleep(0.1)
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *_):
                pass

        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def ask(self, path):
        return profile._post(f"http://127.0.0.1:{self.server.server_port}{path}", b"token=a", {})

    def test_only_a_complete_answer_on_time_counts(self):
        self.assertEqual(self.ask("/good"), (200, {"active": False}))
        self.assertEqual(self.ask("/redirect"), (302, None))
        for path in ("/truncated", "/html", "/empty", "/long"):
            with self.subTest(path=path), self.assertRaises(profile._TRANSPORT_ERRORS):
                self.ask(path)

    def test_a_slow_answer_does_not_hold_the_request(self):
        started = time.monotonic()
        with self.assertRaises(profile._TRANSPORT_ERRORS):
            self.ask("/slow")
        self.assertLess(time.monotonic() - started, 5)


class ConfigurationTests(unittest.TestCase):
    def test_partial_or_ambiguous_trust_does_not_start(self):
        configuration()
        for change in (
            {"external_identity_issuer": "http://id.example.test"},
            {"external_identity_introspection_url": ""},
            # The name is listed, but the issuer is what the browser opens.
            {"external_identity_issuer": "http://kroniam:8000", "external_identity_private_hosts": "kroniam"},
            {"external_identity_introspection_url": "http://kroniam:8000/oauth/introspect", "external_identity_private_hosts": "operational"},
            {"external_identity_resource": ""},
            {"external_identity_organization": ""},
            {"external_identity_client_secret": ""},
            {"external_identity_client_secret": "internal-example"},
            {"internal_token": ""},
            {"jwt_revocation_required": False},
            {"jwt_legacy_issuers": [ISSUER]},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError) as error:
                configuration(**change)
            self.assertNotIn("client-example", str(error.exception))

    def test_http_is_only_for_the_listed_names_of_a_private_network(self):
        settings = configuration(
            external_identity_introspection_url="http://kroniam:8000/oauth/introspect",
            external_identity_private_hosts="kroniam,operational",
        )
        self.assertEqual(settings.external_identity_issuer, ISSUER)
        for value, listed, trusted in (
            ("https://id.example.test", "", True), ("http://localhost:1", "", True), ("http://kroniam:8000/a", "kroniam", True),
            ("http://kroniam:8000", "", False), ("http://kroniam:8000", "kroniam-other", False), ("ftp://kroniam", "kroniam", False),
            # An address or a complete name could be outside, even when somebody lists it.
            ("http://203.0.113.9", "203.0.113.9", False), ("http://id.example.test", "id.example.test", False),
            ("http://[2001:db8::1]", "2001:db8::1", False), ("http://3405803785", "3405803785", False),
            ("http://user@kroniam", "kroniam", False), ("https://", "", False), ("", "", False),
        ):
            self.assertIs(profile.is_trusted_address(value, listed), trusted, (value, listed))

    def test_both_apis_share_one_profile(self):
        root = Path(__file__).resolve().parents[3]
        copies = {
            (root / f"backend/{name}/app/core/external_identity.py").read_text(encoding="utf-8")
            for name in ("operational", "agent")
        }
        self.assertEqual(len(copies), 1)
        # The switch and what it demands go together in both.
        backend = (root / "deploy/compose/backend.yml").read_text(encoding="utf-8")
        for line in ("EXTERNAL_IDENTITY_ENABLED: ${EXTERNAL_IDENTITY_ENABLED:-true}", 'JWT_REVOCATION_REQUIRED: "true"'):
            self.assertEqual(backend.count(line), 2)
        # An empty variable would hide the file that init writes.
        self.assertNotIn("EXTERNAL_IDENTITY_ORGANIZATION", backend)
        for path in (*root.glob("compose*.yaml"), *(root / "deploy/compose").glob("*.yml")):
            # Auth and KronIAM keep separate companies: nothing moves people between them.
            self.assertNotIn("IDENTITY_AUTHORITY_ENFORCED", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
