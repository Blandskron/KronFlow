"""Browser session for KronIAM on the CRM origin. Explicitly started and disabled by default.

    uvicorn --factory app.main:create_app --no-access-log

The browser only holds an opaque HttpOnly cookie. Access tokens are kept encrypted on the
server and each one is sent only to the API it was issued for. Any doubt closes or denies.
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from ipaddress import ip_address
from typing import Literal
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from app.json_logs import configure_json_logs
from app.oidc import Client, Provider, Rejected, Unavailable, request as send_json
from app.store import Store, fingerprint
from app.transport import TRANSPORT_ERRORS, is_trusted_address, opener as api_opener

APIS = ("operational", "agent")
MAX_BODY_BYTES = 11 * 1024 * 1024
LOGIN_SECONDS = 600
RENEW_BEFORE_SECONDS = 30
# KronIAM does not notify a suspension, so every open tab and long answer asks again this often.
# The commitment is 60 seconds. The difference is for the slowest answer of each service.
CHECK_SECONDS = 20
# Tells the APIs which issuer to ask. The gateway removes it from every request from outside.
CHANNEL = {"X-KronFlow-Identity": "kroniam"}
REQUEST_HEADERS = ("accept", "accept-language", "content-type", "idempotency-key", "if-match", "if-none-match", "x-correlation-id")
RESPONSE_HEADERS = ("content-type", "content-disposition", "content-language", "etag", "retry-after", "x-correlation-id")
# Only paths of the CRM. No query, encoding, backslash or second slash that could change the origin.
# The page of an invitation keeps its token in the browser: it never travels in an address.
RETURN_PATH = re.compile(r"/app(?:/[A-Za-z0-9_-]+)*|/invitation|/platform")
# What Operational says to the person, with the envelope of its errors.
REFUSAL = re.compile(r"(?:OPERATIONAL_\d{3}_)?([A-Z_]{3,60})")
# Creating a company also creates its schema.
COMPANY_SECONDS = 60
API_PATH = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@%/-]*")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BFF_", hide_input_in_errors=True, env_ignore_empty=True, secrets_dir=os.getenv("KRONFLOW_SETTINGS_DIR")
    )
    public_origin: str
    issuer: str
    # The only organization of KronIAM whose people may enter. It never says which tenant.
    organization: str = Field(min_length=1)
    # Where this service calls KronIAM, when it is not by its public address.
    internal_issuer_url: str = ""
    # Names, separated by commas, that may be called over HTTP inside a private network.
    private_hosts: str = ""
    redis_url: SecretStr
    # Comma separated Fernet keys. The first one encrypts and the rest only decrypt.
    session_keys: SecretStr
    context_url: str
    context_token: SecretStr
    operational_url: str
    operational_resource: str
    operational_client_id: str
    operational_client_secret: SecretStr
    agent_url: str
    agent_resource: str
    agent_client_id: str
    agent_client_secret: SecretStr
    idle_seconds: int = Field(default=3600, ge=60, le=86400)
    session_seconds: int = Field(default=28800, ge=300, le=86400)
    # Sign-ins that one address may start each minute. An office shares one address.
    login_rate_per_minute: int = Field(default=30, ge=1)
    # Companies that one address may create each hour. Operational also limits each person.
    company_rate_per_hour: int = Field(default=10, ge=1)
    # Questions about invitations that one address may make each minute.
    invitation_rate_per_minute: int = Field(default=30, ge=1)
    # Proxies in front of this service that set X-Forwarded-For. 0 ignores the header.
    trusted_proxy_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self):
        self.internal_issuer_url = self.internal_issuer_url or self.issuer
        public = ("public_origin", "issuer")
        for name in (*public, "internal_issuer_url", "context_url", "operational_url", "agent_url"):
            value = getattr(self, name)
            if not is_trusted_address(value, "" if name in public else self.private_hosts):
                raise ValueError(f"BFF_{name} must be HTTPS, loopback or a listed private host")
            if value.endswith("/") or (name == "public_origin" and urlsplit(value).path):
                raise ValueError(f"BFF_{name} must not end in a path separator")
        if self.operational_resource == self.agent_resource or self.operational_client_id == self.agent_client_id:
            raise ValueError("each API needs its own audience and client")
        values = [
            secret.get_secret_value()
            for secret in (self.context_token, self.session_keys, self.operational_client_secret, self.agent_client_secret)
        ]
        if not all(values) or len(set(values)) != len(values):
            raise ValueError("BFF secrets must be present and independent")
        return self


class Failure(Exception):
    def __init__(self, status, code, message, end=False):
        self.status, self.code, self.message, self.end = status, code, message, end


def ended():
    return Failure(401, "SESSION_ENDED", "Tu sesión terminó. Vuelve a ingresar.", end=True)


def second_factor_required():
    return Failure(403, "SECOND_FACTOR_REQUIRED", "Tu cuenta necesita un segundo factor para entrar a este espacio.")


def unavailable():
    return Failure(503, "IDENTITY_UNAVAILABLE", "No pudimos confirmar tu sesión. Intenta nuevamente.")


def client_address(request: Request, proxies: int) -> str:
    """Same rule as Operational and Auth: only the right-most hops, written by our own proxies, count."""
    peer = request.client.host if request.client else "unknown"
    hops = [hop.strip() for value in request.headers.getlist("x-forwarded-for") for hop in value.split(",") if hop.strip()]
    if not proxies or not hops:
        return peer
    try:
        return str(ip_address(hops[-min(proxies, len(hops))]))
    except ValueError:
        return peer


class Bff:
    def __init__(self, settings: Settings, redis, send=send_json, opener=api_opener):
        self.settings, self.send, self.opener = settings, send, opener
        self.secure = settings.public_origin.startswith("https://")
        prefix = "__Host-" if self.secure else ""
        self.session_cookie, self.login_cookie = prefix + "kronflow_session", prefix + "kronflow_login"
        self.urls = {name: getattr(settings, name + "_url") for name in APIS}
        self.provider = Provider(
            settings.issuer,
            settings.organization,
            {
                name: Client(
                    getattr(settings, name + "_client_id"),
                    getattr(settings, name + "_client_secret").get_secret_value(),
                    getattr(settings, name + "_resource"),
                )
                for name in APIS
            },
            settings.public_origin + "/bff/callback",
            send,
            settings.internal_issuer_url,
        )
        keys = settings.session_keys.get_secret_value().split(",")
        self.store = Store(redis, keys, settings.idle_seconds, settings.session_seconds)

    # Authority

    def ask(self, action, meta, body, seconds=5):
        """One question to the authority about the person of this session, never about who the browser says."""
        try:
            return self.send(
                f"{self.settings.context_url}/internal/identity/v1/{action}",
                json.dumps({"issuer": self.settings.issuer, "subject": meta["sub"], "issued_at": meta["since"], **body}).encode(),
                {
                    "Content-Type": "application/json",
                    # The first one, during a rotation.
                    "X-Internal-Token": self.settings.context_token.get_secret_value().split()[0],
                },
                seconds,
            )
        except Unavailable:
            raise unavailable() from None

    @staticmethod
    def person(meta):
        """What KronIAM said of them when they signed in."""
        return {"email": meta["email"], "email_verified": meta.get("email_verified") is True, "name": meta["name"]}

    def act(self, session, action, body, seconds=5):
        """Something they may do before having a company. Operational decides and explains a refusal."""
        meta = session["meta"]
        self.check(session)
        status, answer = self.ask(action, meta, {**self.person(meta), **body}, seconds)
        answer = answer if isinstance(answer, dict) else {}
        if status == 200 and isinstance(answer.get("data"), dict):
            return answer["data"]
        code = REFUSAL.fullmatch(str(answer.get("error_code")))
        if status not in (403, 404, 409, 422) or not code:
            raise unavailable()
        raise Failure(status, code.group(1), str(answer.get("detail"))[:300])

    def entered(self, session, tenant_id):
        """They have a new company: the session shows it."""
        found = self.describe({**session, "tenant": tenant_id})
        if not self.store.save_tenant(session, tenant_id):
            raise ended()
        return found

    def context(self, meta, signing_in=False):
        """Live actor and tenants. `since` makes every session older than a cut useless.

        Without tenants the person has no company yet: they only see who they are and sign out.
        """
        status, data = self.ask("sign-in" if signing_in else "session", meta, self.person(meta) if signing_in else {})
        if status == 403:
            raise ended()
        data = data.get("data") if status == 200 and isinstance(data, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("tenants"), list):
            raise unavailable()
        if meta.get("actor") not in (None, data["actor_id"]):
            raise ended()
        return data

    def confirm(self, session):
        """The context of an open session, which ends here if the person lost their access."""
        try:
            return self.context(session["meta"])
        except Failure as failure:
            if failure.end:
                self.close(session)
            raise

    def check(self, session):
        """Ask KronIAM and the authority now, and end the session if either withdrew the access."""
        access = self.token(session, "operational")
        try:
            active = self.provider.is_active("operational", access)
        except Unavailable:
            raise unavailable() from None
        if not active:
            # Only the renewal tells a lost token from a lost access.
            self.token(session, "operational", rejected=access)
        return self.confirm(session)

    def grant(self, session, context, tenant_id):
        """What the person may do in one tenant. Its changes end the answers in progress."""
        tenant = next((t for t in context["tenants"] if t["tenant_id"] == tenant_id), None)
        if tenant is None:
            raise Failure(403, "TENANT_DENIED", "No tienes acceso a ese espacio de trabajo.")
        if self.lacks_second_factor(session, tenant):
            raise second_factor_required()
        return {key: tenant[key] for key in ("membership_id", "roles", "permissions", "subscription")}

    @staticmethod
    def lacks_second_factor(session, tenant):
        return tenant.get("second_factor_required") is not False and session["meta"].get("acr") != "2"

    def close(self, session, everywhere=False):
        done = True
        for found in self.store.close(session, everywhere):
            for api in APIS:
                done = self.provider.revoke(api, found[api]) and done
        return done

    # Session

    def session(self, request: Request, mutation=True, touch=True):
        """Load the session of the cookie. Everything except reading it needs the CSRF token."""
        if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            raise Failure(403, "ORIGIN_DENIED", "Origen no permitido.")
        origin = request.headers.get("origin")
        unsafe = request.method not in ("GET", "HEAD")
        if (origin or unsafe) and origin != self.settings.public_origin:
            raise Failure(403, "ORIGIN_DENIED", "Origen no permitido.")
        cookie = request.cookies.get(self.session_cookie, "")
        session = self.store.load(cookie) if cookie else None
        if session is None:
            raise ended()
        if mutation:
            supplied = request.headers.get("x-kronflow-csrf", "")
            if not secrets.compare_digest(supplied.encode(), session["meta"]["csrf"].encode()):
                raise Failure(403, "CSRF_FAILED", "La sesión cambió en otra pestaña. Recarga la página.")
        if touch and not self.store.touch(session):
            self.close(session)
            raise ended()
        return session

    def describe(self, session, outage=False):
        """Who the person is and what they may do. With `outage`, also while KronIAM does not answer."""
        meta = session["meta"]
        try:
            context = self.check(session)
        except Failure as failure:
            if not outage or failure.status != 503:
                raise
            # It carries no data of the CRM, and each API still asks KronIAM. The authority has to answer.
            context = self.confirm(session)
        tenants = context["tenants"]
        tenant = next((t for t in tenants if t["tenant_id"] == session["tenant"]), tenants[0] if tenants else None)
        plan = tenant and tenant["subscription"]
        blocked = bool(tenant) and self.lacks_second_factor(session, tenant)
        return {
            "csrf_token": meta["csrf"],
            "expires_at": meta["expires"],
            "user": {
                "id": context["actor_id"], "email": meta["email"], "is_active": True,
                "profile": {
                    "display_name": meta["name"], "avatar_url": context.get("avatar_url", ""), "email_verified": meta.get("email_verified") is True,
                    "mfa_enabled": meta.get("acr") == "2",
                },
            },
            "tenant": tenant and {
                "id": tenant["tenant_id"], "slug": tenant["slug"], "name": tenant["name"],
                "logo_url": tenant["logo_url"], "country": tenant["country"], "status": "active",
                "plan": plan["plan"], "subscription_status": plan["status"], "subscription": plan,
            },
            "tenants": [{"id": t["tenant_id"], "name": t["name"]} for t in tenants],
            # Of the whole installation. The authority decides again with each action.
            "administrator": context.get("administrator") is True,
            "roles": tenant["roles"] if tenant else [],
            "permissions": tenant["permissions"] if tenant and not blocked else [],
            "second_factor_required": blocked, "second_factor_url": self.settings.issuer + "/account/second-factor/",
            "account_url": self.settings.issuer + "/account/",
            "subscription": plan, "onboarding_required": not tenant,
        }

    def token(self, session, api, rejected=None):
        """A usable access token. Tabs and processes share one renewal through the Redis lock."""
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            current = self.store.reload(session)
            if current is None:
                raise ended()
            if self.usable(current[api], rejected):
                return current[api]["access"]
            owner = self.store.lock(session, api)
            if owner:
                try:
                    return self.renew(session, api, owner, rejected)
                finally:
                    self.store.unlock(session, api, owner)
            time.sleep(0.1)
        raise unavailable()

    @staticmethod
    def usable(tokens, rejected):
        return tokens["exp"] - time.time() > RENEW_BEFORE_SECONDS and tokens["access"] != rejected

    def renew(self, session, api, owner, rejected):
        current = self.store.reload(session)
        if current is None:
            raise ended()
        if self.usable(current[api], rejected):
            return current[api]["access"]
        try:
            # Before, so that an outage does not spend a refresh token.
            self.context(current["meta"])
            tokens = self.provider.refresh(api, current[api]["refresh"])
        except Unavailable:
            raise unavailable() from None
        except (Rejected, Failure) as failure:
            if isinstance(failure, Failure) and not failure.end:
                raise
            self.close(current)
            raise ended() from None
        # The old refresh token is spent: keep the new one first, unusable until confirmed.
        if not self.store.save_tokens(session, api, owner, {**tokens, "exp": 0}):
            self.provider.revoke(api, tokens)
            self.close(current)
            raise ended()
        # After, because the token could have been issued right after a change of authority.
        self.confirm(current)
        if not self.store.save_tokens(session, api, owner, tokens):
            raise ended()
        return tokens["access"]

    # Sign-in

    def authorize(self, api, browser, login, prompt=""):
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        url = self.provider.authorization_url(api, state, nonce, verifier, prompt)
        self.store.put_login(
            state, {**login, "api": api, "browser": fingerprint(browser), "nonce": nonce, "verifier": verifier},
            LOGIN_SECONDS,
        )
        return url

    def callback(self, request: Request):
        """Return (next URL, new session cookie or None)."""
        query = request.query_params
        single = all(len(query.getlist(name)) <= 1 for name in ("state", "code", "iss", "error"))
        login = self.store.take_login(query["state"]) if single and query.get("state") else None
        browser = request.cookies.get(self.login_cookie, "")
        if not login or not secrets.compare_digest(login["browser"], fingerprint(browser)):
            return "/login?identity=expired", None
        api, held = login["api"], login.get("tokens", {})

        def fail(reason):
            for name, tokens in held.items():
                self.provider.revoke(name, tokens)
            return "/login?identity=" + reason, None

        try:
            required = self.provider.metadata().get("authorization_response_iss_parameter_supported")
            if query.get("iss", None if required else self.settings.issuer) != self.settings.issuer:
                return fail("failed")
            if query.get("error") or not query.get("code"):
                return fail("cancelled" if query.get("error") == "access_denied" else "failed")
            tokens, claims = self.provider.exchange(api, query["code"], login["verifier"], login["nonce"])
            held = {**held, api: tokens}
            person = login.get("person") or {
                "sub": claims["sub"],
                "email": str(claims.get("email") or "")[:254],
                "name": str(claims.get("name") or "")[:150],
                # KronIAM only says it when it is true.
                "email_verified": claims.get("email_verified") is True,
                # How and when they proved who they are. For the actions that will ask for more.
                **{name: claims.get(name) for name in ("acr", "amr", "auth_time")},
            }
            if claims["sub"] != person["sub"]:
                return fail("failed")
            # They were asked to prove it again: an older sign-in does not count.
            if login.get("again") and not (type(person["auth_time"]) is int and person["auth_time"] > login["since"] - 60):
                return fail("failed")
            meta = {**person, "since": login["since"]}
            # Someone suspended or blocked gets nothing, not even while the second API is pending.
            found = self.context(meta, signing_in=set(held) == set(APIS))
            # Without a company there is nobody to fix yet: `proxy` asks again.
            meta["actor"] = found["actor_id"] if found["tenants"] else None
            if set(held) != set(APIS):
                following = next(name for name in APIS if name not in held)
                carried = {key: login[key] for key in ("since", "return_to", "again", "replaces")}
                return self.authorize(following, browser, {**carried, "tokens": held, "person": person}), None
            # The cookie is Strict: coming from another site it is missing here, but not when they left.
            older = {login["replaces"], self.store.key(request.cookies.get(self.session_cookie, ""))}
            cookie = self.store.create(meta, held)
            for previous in filter(None, map(self.store.load_key, older)):
                if previous["tenant"] and previous["meta"]["sub"] == meta["sub"]:
                    self.store.save_tenant(self.store.load(cookie), previous["tenant"])
                self.close(previous)
            if login.get("again") and meta["acr"] != "2":
                # It was for an action that needs it: explain how to configure it.
                return "/second-factor", cookie
            return login["return_to"], cookie
        except Rejected:
            return fail("failed")
        except Unavailable:
            return fail("unavailable")
        except Failure as failure:
            return fail("denied" if failure.end else "unavailable")

    # Proxy

    def signed(self, meta, access):
        """How and when the person signed in, for one token. KronIAM does not say it to the APIs."""
        level, at = meta.get("acr"), meta.get("auth_time")
        if not isinstance(level, str) or type(at) is not int:
            return {}
        # The credential for Operational, which is the one that checks it. The first one, during a rotation.
        key = self.settings.context_token.get_secret_value().split()[0]
        message = f"kronflow-sign-in {hashlib.sha256(access.encode()).hexdigest()} {level} {at}"
        return {"X-KronFlow-Sign-In": f"{level} {at} {hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()}"}

    def forward(self, meta, api, method, path, query, headers, body, access):
        url = f"{self.urls[api]}/api/v1/{path}" + (f"?{query}" if query else "")
        call = urllib.request.Request(
            url, data=body or (b"" if method in ("POST", "PUT", "PATCH") else None), method=method,
            headers={**headers, **CHANNEL, **self.signed(meta, access), "Authorization": "Bearer " + access},
        )
        try:
            return self.opener.open(call, timeout=120)
        except urllib.error.HTTPError as response:
            return response
        except TRANSPORT_ERRORS:
            raise Failure(503, "API_UNAVAILABLE", "El servicio no está disponible.") from None

    def proxy(self, request: Request, api, path, body):
        session = self.session(request)
        # Before the API decides, so that no change is missed while it answers.
        checked, context = time.monotonic(), self.confirm(session)
        if not context["tenants"]:
            raise Failure(403, "COMPANY_REQUIRED", "Primero necesitas una empresa.")
        headers = {name: request.headers[name] for name in REQUEST_HEADERS if name in request.headers}
        # Each tab says which tenant it shows. The API authorizes it against the live membership.
        tenant = request.headers.getlist("x-tenant-id")
        if len(tenant) != 1 or not re.fullmatch(r"[1-9][0-9]{0,17}", tenant[0]):
            raise Failure(403, "TENANT_REQUIRED", "Selecciona un espacio de trabajo.")
        headers["X-Tenant-ID"] = tenant[0]
        granted = self.grant(session, context, int(tenant[0]))
        query = request.scope["query_string"].decode("ascii", "strict")
        access = self.token(session, api)
        response = self.forward(session["meta"], api, request.method, path, query, headers, body, access)
        if response.status == 401:
            # Refused before reaching the operation, so repeating it once is safe.
            response.close()
            access = self.token(session, api, rejected=access)
            response = self.forward(session["meta"], api, request.method, path, query, headers, body, access)
        if response.status == 401 or 300 <= response.status < 400 and response.status != 304:
            response.close()
            raise Failure(502, "API_REJECTED", "El servicio rechazó la solicitud.")
        return response, self.content(session, response, int(tenant[0]), granted, checked)

    def content(self, session, response, tenant_id, granted, checked):
        """The body, cut as soon as the person may no longer read it. The browser sees an incomplete answer."""
        with response:
            while chunk := response.read(65_536):
                if time.monotonic() - checked > CHECK_SECONDS:
                    checked = time.monotonic()
                    if self.grant(session, self.check(session), tenant_id) != granted:
                        raise Failure(403, "ACCESS_CHANGED", "Tu acceso cambió. Vuelve a intentarlo.")
                yield chunk


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tenant_id: int = Field(gt=0, lt=2**63)


class NewCompany(BaseModel):
    """Operational checks each field. Here only that nothing else goes."""

    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=180)
    legal_name: str = Field(default="", max_length=220)
    tax_id: str = Field(default="", max_length=64)
    country: str = Field(default="CL", min_length=2, max_length=2)


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    token: str = Field(min_length=20, max_length=128)


class Order(BaseModel):
    """What an action of the administration needs. Operational knows each one and checks it."""

    model_config = ConfigDict(extra="forbid", strict=True)
    input: dict[str, str | int | None] = Field(default_factory=dict, max_length=10)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirmed: Literal[True]


def shown_tenant(request: Request):
    """The tenant of the tab, when it already has one. It is only a preference: the authority decides."""
    value = request.headers.get("x-tenant-id", "")
    return {"tenant": int(value)} if re.fullmatch(r"[1-9][0-9]{0,17}", value) else {}


class SignOut(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    everywhere: bool = False


def upstream_path(raw: bytes, api: str) -> str:
    """The path exactly as received, refusing anything another parser could read differently."""
    path = raw.decode("ascii", "replace").split("?")[0].removeprefix(f"/bff/api/{api}/")
    plain = unquote(path)
    segments = plain.split("/")
    if (
        not API_PATH.fullmatch(path)
        or plain.count("/") != path.count("/")
        or "\\" in plain or "%" in plain or not plain.isprintable()
        or any(part in (".", "..") for part in segments)
        or "" in segments[:-1]
    ):
        raise Failure(400, "INVALID_PATH", "Ruta no válida.")
    return path


# Last barrier: nothing here logs a token, a code or personal data.
SENSITIVE = re.compile(r"[A-Za-z0-9_~+/=-]{24,}|[^\s@]+@[^\s@]+|(?<=\?)\S+")


def redact(text: str) -> str:
    return SENSITIVE.sub("[REDACTED]", text)


class Protect:
    """Headers of every answer. Not `@app.middleware`: that one ends as complete an answer that was cut."""

    HEADERS = {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        # An uploaded document must never run as a page of the CRM.
        "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'",
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def protected(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(self.HEADERS)
            await send(message)

        await self.app(scope, receive, protected if scope["type"] == "http" else send)


def create_app(settings: Settings | None = None, redis=None, **overrides) -> FastAPI:
    configure_json_logs("bff", redact)
    settings = settings or Settings()
    if redis is None:
        from redis import Redis

        redis = Redis.from_url(
            settings.redis_url.get_secret_value(), decode_responses=True, socket_timeout=2, socket_connect_timeout=2
        )
    bff = Bff(settings, redis, **overrides)

    @asynccontextmanager
    async def lifespan(_):
        yield
        redis.close()

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)
    app.state.bff = bff

    def cookie(response, name, value, seconds, samesite):
        response.set_cookie(
            name, value, max_age=seconds, path="/", secure=bff.secure, httponly=True, samesite=samesite
        )

    app.add_middleware(Protect)

    def problem(failure):
        body = {"success": False, "code": failure.code, "message": failure.message, "details": {}}
        response = JSONResponse(body, failure.status)
        if failure.end:
            cookie(response, bff.session_cookie, "", 0, "strict")
        return response

    @app.exception_handler(Failure)
    async def failed(_, failure):
        return problem(failure)

    @app.exception_handler(RedisError)
    async def store_down(_, __):
        return problem(unavailable())

    @app.exception_handler(RequestValidationError)
    async def invalid(_, __):
        return problem(Failure(422, "INVALID_REQUEST", "Solicitud no válida."))

    @app.get("/bff/health")
    def health():
        redis.ping()
        return {"status": "ok"}

    @app.get("/bff/login")
    def login(request: Request, return_to: str = "", again: bool = False, create: bool = False):
        target = return_to if len(return_to) <= 200 and RETURN_PATH.fullmatch(return_to) else "/app/home"
        browser = request.cookies.get(bff.login_cookie) or secrets.token_urlsafe(32)
        try:
            if bff.store.count("login", client_address(request, settings.trusted_proxy_count)) > settings.login_rate_per_minute:
                return RedirectResponse("/login?identity=limited", 303)
            replaces = bff.store.key(request.cookies.get(bff.session_cookie, ""))
            url = bff.authorize(
                "operational", browser, {"since": time.time(), "return_to": target, "again": again, "replaces": replaces},
                "login" if again else "create" if create else "",
            )
        except (Unavailable, RedisError):
            return RedirectResponse("/login?identity=unavailable", 303)
        response = RedirectResponse(url, 303)
        # Lax: it has to come back from the provider. It only ties the callback to this browser.
        cookie(response, bff.login_cookie, browser, LOGIN_SECONDS, "lax")
        return response

    @app.get("/bff/callback")
    def callback(request: Request):
        try:
            target, session = bff.callback(request)
        except RedisError:
            target, session = "/login?identity=unavailable", None
        response = RedirectResponse(target, 303)
        if session:
            cookie(response, bff.session_cookie, session, settings.session_seconds, "strict")
        return response

    @app.get("/bff/session")
    def session(request: Request):
        if not request.cookies.get(bff.session_cookie):
            return Response(status_code=204)
        current = bff.session(request, mutation=False)
        return {"success": True, "data": bff.describe({**current, **shown_tenant(request)}, outage=True)}

    @app.get("/bff/session/watch")
    async def watch(request: Request):
        """Answers after a while with the session as it is then, or says that it ended.

        The tab asks again at once. A background tab delays its timers, but not an answer. It does not
        count as activity, and it holds no thread while it waits.
        """
        try:
            await run_in_threadpool(bff.session, request, False, False)
            await asyncio.sleep(CHECK_SECONDS)
            current = await run_in_threadpool(bff.session, request, False, False)
            return {"success": True, "data": await run_in_threadpool(bff.describe, {**current, **shown_tenant(request)})}
        except Failure as failure:
            # Meanwhile they may have signed in again in another tab: the cookie is no longer this one.
            failure.end = False
            raise

    @app.post("/bff/tenant")
    def tenant(request: Request, body: Selection):
        current = bff.session(request)
        found = bff.describe({**current, "tenant": body.tenant_id})
        if not found["tenant"] or found["tenant"]["id"] != body.tenant_id:
            raise Failure(403, "TENANT_DENIED", "No tienes acceso a ese espacio de trabajo.")
        if not bff.store.save_tenant(current, body.tenant_id):
            raise ended()
        return {"success": True, "data": found}

    def limit(request, name, most, seconds):
        if bff.store.count(name, client_address(request, settings.trusted_proxy_count), seconds) > most:
            raise Failure(429, "TOO_MANY_REQUESTS", "Demasiados intentos desde tu red. Prueba más tarde.")

    @app.post("/bff/companies")
    def create_company(request: Request, body: NewCompany):
        current = bff.session(request)
        limit(request, "company", settings.company_rate_per_hour, 3600)
        made = bff.act(current, "companies", {"company": body.model_dump()}, COMPANY_SECONDS)
        return {"success": True, "data": bff.entered(current, made["tenant_id"])}

    def proven(session):
        meta = session["meta"]
        return {"second_factor_at": meta.get("auth_time") if meta.get("acr") == "2" else None}

    @app.post("/bff/platform/{action}")
    def platform(request: Request, action: str, body: Order):
        """For who administers the installation, who may belong to no company."""
        if not re.fullmatch(r"[a-z]{1,20}(-[a-z]{1,20})?", action):
            raise Failure(404, "NOT_FOUND", "Ruta no encontrada.")
        current = bff.session(request)
        return {"success": True, "data": bff.act(current, f"platform/{action}", {"input": body.input, **proven(current)}, COMPANY_SECONDS)}

    @app.post("/bff/me/export")
    def export_me(request: Request):
        """Also for who left every company: the data is still theirs."""
        current = bff.session(request)
        return {"success": True, "data": bff.act(current, "me/export", proven(current), 30)}

    @app.post("/bff/me/erase")
    def erase_me(request: Request, body: Confirmation):
        current = bff.session(request)
        done = bff.act(current, "me/erase", proven(current), 30)
        bff.close(current, everywhere=True)
        response = JSONResponse({"success": True, "data": done})
        cookie(response, bff.session_cookie, "", 0, "strict")
        return response

    @app.post("/bff/invitations/{action}")
    def invitation(request: Request, action: Literal["preview", "accept", "reject"], body: Invitation):
        current = bff.session(request)
        limit(request, "invitation", settings.invitation_rate_per_minute, 60)
        done = bff.act(current, f"invitations/{action}", body.model_dump())
        if done.get("standing") != "accepted":
            return {"success": True, "data": {"invitation": done, "session": None}}
        return {"success": True, "data": {"invitation": done, "session": bff.entered(current, done["tenant_id"])}}

    @app.post("/bff/logout")
    def logout(request: Request, body: SignOut):
        revoked = bff.close(bff.session(request), body.everywhere)
        try:
            url = bff.provider.end_session_url(settings.public_origin + "/login")
        except Unavailable:
            url = None
        response = JSONResponse({"success": True, "data": {"end_session_url": url, "revoked": revoked}})
        cookie(response, bff.session_cookie, "", 0, "strict")
        return response

    @app.api_route("/bff/api/{api}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def api(request: Request, api: str, path: str):
        if api not in APIS:
            raise Failure(404, "NOT_FOUND", "Ruta no encontrada.")
        target = upstream_path(request.scope["raw_path"], api)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise Failure(413, "BODY_TOO_LARGE", "El archivo supera el tamaño permitido.")
        upstream, content = await run_in_threadpool(bff.proxy, request, api, target, bytes(body))
        headers = {name: upstream.headers[name] for name in RESPONSE_HEADERS if name in upstream.headers}
        return StreamingResponse(content, upstream.status, headers)

    return app
