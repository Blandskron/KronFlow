import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.external_identity import external_principal, require_channel

# How long a second factor is enough for a critical action.
RECENT_SECOND_FACTOR_SECONDS = 900


def hash_secret(secret: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt.encode("utf-8"), 180_000)
    return f"pbkdf2_sha256$180000${salt}${digest.hex()}"


def verify_secret(secret: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, digest = encoded.split("$", 3)
    except ValueError:
        return False
    if algorithm != "pbkdf2_sha256":
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt.encode("utf-8"), int(iterations))
    return hmac.compare_digest(candidate.hex(), digest)


def generate_ingest_key() -> str:
    return f"xik_{secrets.token_urlsafe(32)}"


def generate_tenant_code() -> str:
    return f"xt_{secrets.token_urlsafe(12).replace('-', '').replace('_', '').lower()[:16]}"


@dataclass(frozen=True)
class CurrentPrincipal:
    user_id: str
    tenant_id: int
    membership_id: str | None
    roles: list[str]
    permissions: list[str]
    subscription: dict[str, Any]
    raw_claims: dict[str, Any]

    def has_permission(self, permission: str) -> bool:
        return permission in self.permissions


def credential_matches(presented: str | None, accepted: str) -> bool:
    """`accepted` holds one credential, or two during a rotation."""
    return any(hmac.compare_digest((presented or "").encode(), token.encode()) for token in accepted.split())


CALLER_SETTINGS = {"agent": "agent_caller_token", "mail": "mail_caller_token", "bff": "bff_caller_token", "operator": "operator_token"}


def internal_caller(*allowed: str):
    """Only these callers, each with its own credential, may use the route."""

    def dependency(
        request: Request,
        x_internal_token: str | None = Header(default=None, alias="X-Internal-Token"),
        settings: Settings = Depends(get_settings),
    ) -> None:
        caller = next(
            (name for name, field in CALLER_SETTINGS.items() if credential_matches(x_internal_token, getattr(settings, field))),
            None,
        )
        if caller is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal token")
        request.state.caller = caller
        if caller not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Caller not allowed")

    return dependency


def get_current_principal(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    settings: Settings = Depends(get_settings),
) -> CurrentPrincipal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    require_channel(settings, request)
    context, claims = external_principal(settings, request, authorization.split(" ", 1)[1].strip())
    principal = CurrentPrincipal(
        user_id=str(context["actor_id"]),
        tenant_id=context["tenant_id"],
        membership_id=str(context["membership_id"]),
        roles=context["roles"],
        permissions=context["permissions"],
        subscription=context["subscription"],
        raw_claims=claims,
    )
    request.state.user = principal
    return principal


def require_permission(permission: str):
    def dependency(principal: CurrentPrincipal = Depends(get_current_principal)) -> CurrentPrincipal:
        if not principal.has_permission(permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Missing permission: {permission}")
        return principal

    return dependency


def require_critical_permission(permission: str):
    """For what cannot be undone or takes personal data out: also a recent second factor, whatever the role."""

    def dependency(principal: CurrentPrincipal = Depends(require_permission(permission))) -> CurrentPrincipal:
        given = principal.raw_claims.get("second_factor_at")
        if given is None or time.time() - given > RECENT_SECOND_FACTOR_SECONDS:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Recent second factor required")
        return principal

    return dependency
