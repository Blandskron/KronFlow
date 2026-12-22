"""Task 22: the agent validates its own audience and asks Operational for the context."""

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
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
).decode()
CONTEXT = {
    "actor_id": 9, "tenant_id": 1, "membership_id": 1, "roles": ["MANAGER"],
    "permissions": ["agents.create"], "subscription": {"plan": "free"},
}


@pytest.fixture
def pilot(monkeypatch):
    state = SimpleNamespace(
        claims={"active": True, "iss": ISSUER, "sub": "subject", "aud": [RESOURCE], "exp": int(time.time()) + 600},
        provider=200, context=(200, CONTEXT), auth=(200, {"authority": "auth"}), sent=[],
        settings=Settings(
            _env_file=None, jwt_public_key=PUBLIC, jwt_revocation_required=True, internal_token="internal-example",
            allow_insecure_tenant_header=True, external_identity_enabled=True, external_identity_issuer=ISSUER,
            external_identity_introspection_url=ISSUER + "/oauth/introspect", external_identity_resource=RESOURCE,
            external_identity_client_id="agent-example", external_identity_client_secret="client-example",
            external_identity_context_url="http://localhost:18091", external_identity_context_token="context-example",
        ),
    )

    def transport(url, data, headers):
        state.sent.append((url, data, headers))
        if url.startswith(ISSUER):
            if state.provider != 200:
                raise TimeoutError
            return 200, state.claims
        return state.context if url.endswith("/context") else state.auth

    redis = SimpleNamespace(mget=lambda keys: [None] * len(keys))
    monkeypatch.setattr(profile, "_post", transport)
    monkeypatch.setattr(security, "_get_revocation_redis", lambda url: redis)
    return state


def call(state, token="synthetic-opaque-access-token", tenant="1"):
    headers = [(b"x-tenant-id", tenant.encode())] if tenant else []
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


def test_cross_audience_inactive_and_outage_are_401(pilot):
    original = dict(pilot.claims)
    for change in ({"aud": ["https://operational.example.test"]}, {"active": False}, {"iss": "https://other.example.test"}):
        pilot.claims = {**original, **change}
        denied(401, pilot)
    pilot.claims, pilot.provider = original, 503
    denied(401, pilot)
    assert all("/internal/" not in url for url, *_ in pilot.sent)


def test_foreign_tenant_missing_selection_and_context_outage_are_403(pilot):
    denied(403, pilot, tenant=None)
    denied(403, pilot, tenant="tenant_a")
    # An answer for another tenant is never accepted.
    denied(403, pilot, tenant="2")
    for answer in ((403, None), (503, None), (200, [])):
        pilot.context = answer
        denied(403, pilot)


def test_auth_tokens_need_auth_authority_and_never_fall_back(pilot):
    assert call(pilot, auth_token()).tenant_id == "1"
    assert call(pilot, auth_token(iss="flowkron-auth-service", aud="flowkron")).tenant_id == "1"
    for answer in ((403, None), (503, None)):
        pilot.auth = answer
        denied(401, pilot, auth_token())
    pilot.sent.clear()
    denied(401, pilot, auth_token(aud=RESOURCE))
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    denied(401, pilot, jwt.encode({"user_id": "9"}, other, algorithm="RS256"))
    assert pilot.sent == []


def test_redis_outage_denies_auth_tokens(pilot, monkeypatch):
    monkeypatch.setattr(security, "_get_revocation_redis", lambda url: None)
    denied(401, pilot, auth_token())


def test_disabled_profile_makes_no_requests(pilot):
    pilot.settings = Settings(_env_file=None, jwt_public_key=PUBLIC)
    denied(401, pilot)
    assert call(pilot, auth_token()).tenant_id == "1"
    assert pilot.sent == []
