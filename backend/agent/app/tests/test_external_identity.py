"""Task 22: the agent validates its own audience and asks Operational for the context."""

import hashlib
import json
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from starlette.requests import Request

from app.core import external_identity as profile
from app.core import security
from app.core.config import Settings
from app.core.tenant import tenant_with_permission

ISSUER = "https://id.example.test"
RESOURCE = "https://agent.example.test"
ORGANIZATION = "00000000-0000-4000-8000-0000000000aa"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
).decode()
CONTEXT = {
    "actor_id": 9, "tenant_id": 1, "membership_id": 1, "roles": ["MANAGER"],
    "permissions": ["agents.create"], "subscription": {"plan": "free"},
    "second_factor_required": False, "second_factor_at": None,
}


@pytest.fixture
def pilot(monkeypatch):
    state = SimpleNamespace(
        claims={"active": True, "iss": ISSUER, "sub": "subject", "aud": [RESOURCE], "organization": ORGANIZATION, "exp": int(time.time()) + 600},
        provider=200, context=(200, CONTEXT), auth=(200, {"authority": "auth"}), sent=[],
        settings=Settings(
            _env_file=None, jwt_public_key=PUBLIC, jwt_revocation_required=True, internal_token="internal-example",
            allow_insecure_tenant_header=True, external_identity_enabled=True, external_identity_issuer=ISSUER,
            external_identity_introspection_url=ISSUER + "/oauth/introspect", external_identity_resource=RESOURCE,
            external_identity_organization=ORGANIZATION,
            external_identity_client_id="agent-example", external_identity_client_secret="client-example",
            operational_service_url="http://localhost:18091",
        ),
    )

    def transport(url, data, headers):
        state.sent.append((url, data, headers))
        if url.startswith(ISSUER):
            if state.provider != 200:
                raise TimeoutError
            return 200, state.claims
        status, answer = state.context if url.endswith("/context") else state.auth
        # In the envelope of Operational, and with the credential of this pair.
        assert url.startswith("http://localhost:18091/internal/identity/v1/") and headers["X-Internal-Token"] == "internal-example"
        return status, {"success": True, "data": answer}

    redis = SimpleNamespace(mget=lambda keys: [None] * len(keys))
    monkeypatch.setattr(profile, "_post", transport)
    monkeypatch.setattr(security, "_get_revocation_redis", lambda url: redis)
    return state


def call(state, token="synthetic-opaque-access-token", tenant="1", channel="kroniam", proofs=()):
    headers = [(b"x-tenant-id", tenant.encode())] if tenant else []
    # The session backend marks its requests. A token of Auth comes without the mark.
    if channel and not token.startswith("eyJ"):
        headers.append((b"x-kronflow-identity", channel.encode()))
    headers += [(b"x-kronflow-sign-in", value.encode()) for value in proofs]
    request = Request({"type": "http", "method": "POST", "path": "/api/v1/agent/chat", "headers": headers})
    return security.get_current_principal(request, f"Bearer {token}", tenant, state.settings)


def auth_token(**changes):
    now = int(time.time())
    claims = {
        "user_id": "9", "tenant_id": "1", "jti": "example", "iat": now, "exp": now + 60,
        "iss": "kronflow-auth", "aud": "kronflow", "token_type": "access",
    }
    return jwt.encode({**claims, **changes}, KEY, algorithm="RS256")


def denied(code, *args, **kwargs):
    with pytest.raises(HTTPException) as error:
        call(*args, **kwargs)
    assert error.value.status_code == code


def test_external_context_and_permissions_come_from_operational(pilot, monkeypatch):
    principal = call(pilot)
    assert (principal.user_id, principal.tenant_id, principal.permissions) == ("9", "1", ["agents.create"])
    asked = json.loads(pilot.sent[1][1])
    assert (asked["issuer"], asked["subject"], asked["tenant_id"]) == (ISSUER, "subject", 1)
    # The access token never travels to Operational.
    assert b"synthetic-opaque" not in pilot.sent[1][1]
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    with pytest.raises(HTTPException) as error:
        tenant_with_permission("audit.read")(request, principal)
    assert error.value.status_code == 403


def test_the_second_factor_is_decided_by_operational(pilot):
    call(pilot, proofs=("signed",))
    asked = json.loads(pilot.sent[1][1])
    # It only passes on what it received, with the digest of the token: it cannot check the signature.
    digest = hashlib.sha256(b"synthetic-opaque-access-token").hexdigest()
    assert (asked["sign_in"], asked["token_digest"]) == ("signed", digest)
    for change, allowed in (
        ({"second_factor_required": True}, False), ({"second_factor_required": True, "second_factor_at": 1}, True),
        ({"second_factor_required": True, "second_factor_at": True}, False), ({"second_factor_required": None}, False),
    ):
        pilot.context = (200, {**CONTEXT, **change})
        if allowed:
            assert call(pilot).user_id == "9"
        else:
            denied(403, pilot)
    pilot.context = (200, CONTEXT)
    pilot.sent.clear()
    call(pilot, proofs=("one", "two"))
    assert json.loads(pilot.sent[1][1])["sign_in"] == ""


def test_invalid_tokens_are_401_and_an_outage_is_503(pilot):
    original = dict(pilot.claims)
    for change in ({"aud": ["https://operational.example.test"]}, {"active": False}, {"iss": "https://other.example.test"}):
        pilot.claims = {**original, **change}
        denied(401, pilot)
    for organization in ("another", None):
        pilot.claims = {**original, "organization": organization}
        denied(403, pilot)
    pilot.claims, pilot.provider = original, 503
    denied(503, pilot)
    assert all("/internal/" not in url for url, *_ in pilot.sent)


def test_the_channel_chooses_the_issuer(pilot):
    assert call(pilot, "synthetic.token.with-three-parts").user_id == "9"
    pilot.sent.clear()
    # Without the mark the insecure tenant header of development does not apply either: there is a token.
    denied(401, pilot, channel=None)
    denied(401, pilot, channel="auth")
    assert pilot.sent == []


def test_foreign_tenant_and_missing_selection_are_403_and_context_outage_is_503(pilot):
    denied(403, pilot, tenant=None)
    denied(403, pilot, tenant="tenant_a")
    # An answer for another tenant is never accepted.
    denied(503, pilot, tenant="2")
    for code, answer in ((403, (403, None)), (503, (503, None)), (503, (401, None)), (503, (200, []))):
        pilot.context = answer
        denied(code, pilot)


def test_auth_tokens_need_auth_authority_and_never_fall_back(pilot):
    assert call(pilot, auth_token()).tenant_id == "1"
    assert call(pilot, auth_token(iss="flowkron-auth-service", aud="flowkron")).tenant_id == "1"
    for code, answer in ((401, (403, None)), (503, (503, None))):
        pilot.auth = answer
        denied(code, pilot, auth_token())
    pilot.sent.clear()
    denied(401, pilot, auth_token(aud=RESOURCE))
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    denied(401, pilot, jwt.encode({"user_id": "9"}, other, algorithm="RS256"))
    assert pilot.sent == []


def test_redis_outage_denies_auth_tokens(pilot, monkeypatch):
    monkeypatch.setattr(security, "_get_revocation_redis", lambda url: None)
    denied(401, pilot, auth_token())


def test_without_the_key_of_auth_its_tokens_open_nothing(pilot):
    pilot.settings.jwt_public_key = ""
    denied(401, pilot, auth_token())
    assert pilot.sent == []
    assert call(pilot).user_id == "9"


def test_disabled_profile_makes_no_requests(pilot):
    pilot.settings = Settings(_env_file=None, jwt_public_key=PUBLIC)
    denied(401, pilot)
    assert call(pilot, auth_token()).tenant_id == "1"
    assert pilot.sent == []
