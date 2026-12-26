from dataclasses import dataclass
import hmac
from typing import Any

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.external_identity import external_principal, require_channel


def require_caller(request: Request, name: str, presented: str, accepted: str) -> None:
    """`accepted` holds the credential of that caller, or two during a rotation."""
    if not any(hmac.compare_digest(presented.encode(), token.encode()) for token in accepted.split()):
        raise HTTPException(status_code=401, detail="Invalid internal credentials")
    request.state.caller = name


@dataclass(frozen=True)
class CurrentPrincipal:
    user_id: str
    tenant_id: str
    roles: list[str]
    permissions: list[str]
    raw_claims: dict[str, Any]


def get_current_principal(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    settings: Settings = Depends(get_settings),
) -> CurrentPrincipal:
    if authorization and authorization.lower().startswith("bearer "):
        require_channel(settings, request)
        context, claims = external_principal(settings, request, authorization.split(" ", 1)[1].strip())
        principal = CurrentPrincipal(
            user_id=str(context["actor_id"]),
            tenant_id=str(context["tenant_id"]),
            roles=context["roles"],
            permissions=context["permissions"],
            raw_claims=claims,
        )
        request.state.user = principal
        return principal

    if not authorization and settings.environment == "local" and settings.allow_insecure_tenant_header and x_tenant_id:
        principal = CurrentPrincipal(user_id="local-dev", tenant_id=x_tenant_id, roles=["local"], permissions=["*"], raw_claims={})
        request.state.user = principal
        return principal

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authenticated tenant")
