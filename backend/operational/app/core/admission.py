from collections import OrderedDict, deque
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.network import client_address


ORIGIN_LIMIT = 600
# Protects this process, so each replica has its own.
PROCESS_LIMIT = 3000

_lock = Lock()
_origins = OrderedDict()
_global = deque()


def admit_ingest_request(request: Request):
    origin = client_address(request)
    now = monotonic()
    with _lock:
        while _global and _global[0] <= now - 60:
            _global.popleft()
        if len(_global) >= PROCESS_LIMIT:
            raise HTTPException(status_code=429, detail="Ingest admission limit exceeded")
        if origin not in _origins and len(_origins) >= 4096:
            # Do not evict a live origin and allow an attacker to reset its quota.
            stale = [key for key, values in _origins.items() if not values or values[-1] <= now - 60]
            for key in stale:
                del _origins[key]
            if len(_origins) >= 4096:
                raise HTTPException(status_code=429, detail="Ingest admission capacity exceeded")
        window = _origins.setdefault(origin, deque())
        while window and window[0] <= now - 60:
            window.popleft()
        if len(window) >= ORIGIN_LIMIT:
            raise HTTPException(status_code=429, detail="Ingest origin limit exceeded")
        window.append(now)
        _global.append(now)


def _admitted_by_all_replicas(origin: str) -> bool:
    from app.core.rate_limit import get_limiter  # It imports the tenant resolver, which imports this module.

    return get_limiter(get_settings()).allow_shared(f"origin:{origin}", ORIGIN_LIMIT)


class IngestAdmissionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/ingest/whatsapp/"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        try:
            admit_ingest_request(request)
            if not await run_in_threadpool(_admitted_by_all_replicas, client_address(request)):
                raise HTTPException(status_code=429, detail="Ingest origin limit exceeded")
        except HTTPException as exc:
            return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
        request.state.ingest_admitted = True
        if scope["method"] != "POST":
            return await self.app(scope, receive, send)

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > 1_048_576:
                return await JSONResponse({"detail": "Ingest request exceeds the size limit"}, status_code=413)(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


# Unauthenticated entry points: webhooks, public forms, the public site, webchat, lead capture and MCP.
# The service only ever needs small JSON documents here, so cap them before parsing.
PUBLIC_BODY_PREFIXES = ("/api/v1/public/", "/api/v1/contact/", "/api/v1/forms/", "/api/v1/integrations/leads", "/api/v1/mcp")
PUBLIC_BODY_LIMIT_BYTES = 1_048_576


class PublicBodyLimitMiddleware:
    def __init__(self, app, limit: int = PUBLIC_BODY_LIMIT_BYTES):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] in {"GET", "HEAD", "OPTIONS"}
            or not scope["path"].startswith(PUBLIC_BODY_PREFIXES)
        ):
            return await self.app(scope, receive, send)
        too_large = JSONResponse({"detail": "Request body exceeds the size limit"}, status_code=413)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                declared_length = int(declared)
            except ValueError:
                return await JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)(scope, receive, send)
            if declared_length > self.limit:
                return await too_large(scope, receive, send)

        # Chunked bodies carry no length: buffer up to the limit, then replay once.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > self.limit:
                return await too_large(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)
