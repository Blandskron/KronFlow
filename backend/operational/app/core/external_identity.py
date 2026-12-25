"""External identity profile, disabled by default. Identical in operational and agent.

Trust comes only from configuration: the issuer, introspection URL and audience are
never read from the token. There is no cache, so a revocation applies to the next
request, and no failure ever falls back to the other issuer.

401 means that the token is not valid, 403 that the organization or the person may not use the tenant, and
503 that nobody could tell: the session is still good and the request can be repeated.
"""

import base64
import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote_plus, urlencode, urlsplit

from fastapi import HTTPException, Request

MAX_RESPONSE_BYTES = 262_144
_TRANSPORT_ERRORS = (OSError, ValueError, http.client.HTTPException)
# The session backend names the issuer here. The gateway removes it from every request from outside.
CHANNEL_HEADER = "x-kronflow-identity"
CHANNEL = "kroniam"
# How and when the person signed in. The session backend signs it and only the authority can check it.
SIGN_IN_HEADER = "x-kronflow-sign-in"
# Any bearer token (RFC 6750). Its shape is not part of the contract of KronIAM.
_BEARER_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]{16,4096}=*")
_PRIVATE_HOST = re.compile(r"[a-z][a-z0-9-]*")
# Who decides what a person may do: `(settings, action, body) -> (status, answer)`. Operational keeps the
# companies and sets this to answer by itself. In any other API it stays empty and Operational is asked.
authority = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def is_trusted_address(value: str, private_hosts: str = "") -> bool:
    """HTTPS, or HTTP on this machine or to a name that the operator listed for a private network."""
    url = urlsplit(value)
    if not url.hostname or url.username or url.query or url.fragment:
        return False
    # Never an IP address nor a name with a domain: those could leave the private network.
    listed = _PRIVATE_HOST.fullmatch(url.hostname) and url.hostname in private_hosts.split(",")
    return url.scheme == "https" or url.scheme == "http" and (url.hostname in {"localhost", "127.0.0.1"} or bool(listed))


def validate_settings(settings) -> None:
    """Refuse to start with a partial or ambiguous trust configuration."""
    if not settings.external_identity_enabled:
        return
    hosts = settings.external_identity_private_hosts
    addresses = {
        # The issuer is the public address, and what the browser opens.
        "external_identity_issuer": (settings.external_identity_issuer, ""),
        "external_identity_introspection_url": (settings.external_identity_introspection_url, hosts),
    }
    if hasattr(settings, "operational_service_url"):
        addresses["operational_service_url"] = (settings.operational_service_url, hosts)
    for name, (address, private) in addresses.items():
        if not is_trusted_address(address, private):
            raise ValueError(f"{name} must be HTTPS, loopback or a listed private host")
    secret = settings.external_identity_client_secret.get_secret_value()
    required = (
        settings.external_identity_resource, settings.external_identity_organization, settings.external_identity_client_id, secret,
    )
    if not all(required):
        raise ValueError("external identity requires a resource, an organization, a client and its secret")
    if hasattr(settings, "operational_service_url") and not settings.internal_token:
        raise ValueError("external identity requires internal_token to ask Operational")
    if secret in settings.internal_token.split():
        raise ValueError("external identity secrets must be independent")
    if settings.external_identity_issuer in {settings.jwt_issuer, *settings.jwt_legacy_issuers}:
        raise ValueError("external issuer must differ from Auth")
    if not settings.jwt_revocation_required:
        raise ValueError("external identity requires jwt_revocation_required")


def uses_external_identity(settings, request: Request) -> bool:
    """The channel decides the issuer, never the token, and there is no second attempt with the other one."""
    channel = request.headers.getlist(CHANNEL_HEADER)
    if not channel:
        return False
    if channel != [CHANNEL] or not settings.external_identity_enabled:
        raise HTTPException(401, "Identity channel not accepted")
    return True


def _post(url: str, data: bytes, headers: dict[str, str]) -> tuple[int, Any]:
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with _opener.open(request, timeout=3) as response:
            raw, deadline = b"", time.monotonic() + 3
            # The timeout above is for each read: this one is for all of them.
            while chunk := response.read1(65_536):
                raw += chunk
                if len(raw) > MAX_RESPONSE_BYTES or time.monotonic() > deadline:
                    raise ValueError("response too large or too slow")
            return response.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, None


def _introspect(settings, token: str) -> dict[str, Any]:
    denied = HTTPException(401, "Invalid bearer token")
    if not _BEARER_TOKEN.fullmatch(token):
        raise denied
    pair = ":".join(
        quote_plus(value)
        for value in (settings.external_identity_client_id, settings.external_identity_client_secret.get_secret_value())
    )
    try:
        status, claims = _post(
            settings.external_identity_introspection_url,
            urlencode({"token": token, "token_type_hint": "access_token"}).encode(),
            {
                "Authorization": "Basic " + base64.b64encode(pair.encode()).decode(),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
    except _TRANSPORT_ERRORS:
        status, claims = 503, None
    # Also when it refuses the credentials of this service: that says nothing about the token.
    if status != 200 or not isinstance(claims, dict) or not isinstance(claims.get("active"), bool):
        raise HTTPException(503, "Identity provider unavailable")
    audience = claims.get("aud")
    audience = [audience] if isinstance(audience, str) else audience
    subject, expires, now = claims.get("sub"), claims.get("exp"), time.time()
    if (
        not claims["active"]
        or claims.get("iss") != settings.external_identity_issuer
        or not isinstance(audience, list)
        or settings.external_identity_resource not in audience
        or not isinstance(subject, str)
        or not 0 < len(subject) <= 255
        or type(expires) is not int
        # A longer lifetime would break the issue time derived below.
        or not now < expires <= now + settings.external_identity_max_token_seconds + 5
    ):
        raise denied
    # The token is good, but it speaks for another organization or for none.
    if claims.get("organization") != settings.external_identity_organization:
        raise HTTPException(403, "Organization not accepted")
    return claims


def _ask_authority(settings, action: str, body: dict[str, Any]) -> tuple[int, Any]:
    if authority:
        return authority(settings, action, body)
    try:
        status, answer = _post(
            f"{settings.operational_service_url.rstrip('/')}/internal/identity/v1/{action}",
            json.dumps(body).encode(),
            {"Content-Type": "application/json", "X-Internal-Token": settings.internal_token},
        )
    except _TRANSPORT_ERRORS:
        return 503, None
    return status, answer.get("data") if isinstance(answer, dict) else None


def external_principal(settings, request: Request, token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the product context and the minimal claims of an external access token."""
    claims = _introspect(settings, token)
    # The header only selects a tenant. The membership is what authorizes it.
    selected = request.headers.getlist("x-tenant-id")
    if len(selected) != 1 or not re.fullmatch(r"[1-9][0-9]{0,17}", selected[0]):
        raise HTTPException(403, "Tenant selection required")
    tenant_id = int(selected[0])
    signed = request.headers.getlist(SIGN_IN_HEADER)
    status, context = _ask_authority(
        settings,
        "context",
        {
            "issuer": claims["iss"],
            "subject": claims["sub"],
            "tenant_id": tenant_id,
            # KronIAM publishes no issue time: use the earliest one compatible with exp.
            "issued_at": float(claims["exp"] - settings.external_identity_max_token_seconds),
            "sign_in": signed[0][:200] if len(signed) == 1 else "",
            "token_digest": hashlib.sha256(token.encode()).hexdigest(),
        },
    )
    if status == 403:
        raise HTTPException(403, "Identity is not authorized for this tenant")
    if status != 200 or not isinstance(context, dict) or context.get("tenant_id") != tenant_id:
        raise HTTPException(503, "Identity context unavailable")
    second_factor_at = context.get("second_factor_at")
    if context.get("second_factor_required") is not False and type(second_factor_at) is not int:
        raise HTTPException(403, "Second factor required")
    return context, {
        "iss": claims["iss"], "sub": claims["sub"], "exp": claims["exp"], "second_factor_at": second_factor_at,
    }


def require_auth_authority(settings, claims: dict[str, Any]) -> None:
    """While both issuers coexist, a valid Auth token also needs Auth to own the actor."""
    if not settings.external_identity_enabled:
        return
    actor = str(claims["user_id"])
    status = 403
    if re.fullmatch(r"[1-9][0-9]{0,17}", actor):
        status, _ = _ask_authority(settings, "auth", {"actor_id": int(actor), "issued_at": float(claims["iat"])})
    if status == 403:
        raise HTTPException(401, "Token authority cannot be confirmed")
    if status != 200:
        raise HTTPException(503, "Identity context unavailable")
