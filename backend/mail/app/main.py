import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from .config import get_settings
from .errors import MailError
from .idempotency import build_idempotency_store
from .json_logs import configure_json_logs, route_template, safe_trace_id, trace_scope
from .models import (
    EmailSendRequest,
    EmailSendResponse,
    ErrorResponse,
    LegacyMailRequest,
)
from .rate_limit import RateLimiter, enforce_rate_limit
from .resend_provider import ResendEmailProvider
from .security import ClientIdentity, authenticate_client, authorize_sender
from .service import EmailService
from .webhooks import build_webhook_event_store, handle_webhook

InternalClient = Annotated[ClientIdentity, Depends(authenticate_client)]

_REDACTIONS = (
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\b(?:re|whsec)_[A-Za-z0-9_+/=]{8,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<![\w.-])\+?\d{9,15}(?![\w.-])"), "[REDACTED_PHONE]"),
)


def redact(text: str) -> str:
    """Last barrier: log calls already avoid recipients, subjects, content and credentials."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


configure_json_logs("mail", redact)
logger = logging.getLogger("kronflow.mail")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.getLogger().setLevel(settings.log_level.upper())
    client = httpx.AsyncClient(
        base_url=settings.resend_base_url.rstrip("/"),
        timeout=settings.resend_timeout_seconds,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
    )
    store = build_idempotency_store(
        settings.redis_url,
        ttl_seconds=settings.idempotency_ttl_seconds,
        lock_seconds=settings.idempotency_lock_seconds,
    )
    webhook_store = build_webhook_event_store(
        settings.redis_url,
        ttl_seconds=settings.webhook_dedup_ttl_seconds,
        allow_memory_fallback=not settings.is_production,
    )
    if store.backend == "memory":
        logger.warning("idempotency_store=memory: not shared between replicas nor kept across restarts")
    # Its own client: the provider's credentials and this one never share a request.
    operational = httpx.AsyncClient(
        base_url=settings.operational_service_url.rstrip("/"), timeout=10, trust_env=False,
        headers={"X-Internal-Token": settings.operational_internal_token},
    )
    app.state.settings = settings
    app.state.operational = operational
    app.state.provider = ResendEmailProvider(settings, client)
    app.state.idempotency = store
    app.state.webhook_store = webhook_store
    app.state.email_service = EmailService(settings, app.state.provider, store)
    app.state.rate_limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds)
    app.state.audit_logger = logging.getLogger("kronflow.mail.audit")
    logger.info("startup env=%s senders=%s clients=%s store=%s", settings.app_env, len(settings.senders), len(settings.clients), store.backend)
    try:
        yield
    finally:
        await client.aclose()
        await operational.aclose()
        for resource in (store, webhook_store):
            if hasattr(resource, "close"):
                await resource.close()
        logger.info("shutdown complete")


app = FastAPI(
    title="KronFlow Mail",
    description="Gateway interno de correo transaccional de KronFlow sobre la API HTTPS de Resend.",
    version="1.1.0",
    lifespan=lifespan,
)


def _error(status_code: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": {"code": code, "message": message}}, headers=headers)


@app.exception_handler(MailError)
async def mail_error_handler(request: Request, exc: MailError):
    return _error(exc.status_code, exc.code, exc.message, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # Echo where and why, never the submitted values (recipients, bodies).
    errors = [
        {"loc": list(error.get("loc", ())), "msg": error.get("msg", ""), "type": error.get("type", "")}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=jsonable_encoder(
            {"detail": {"code": "VALIDATION_ERROR", "message": "La solicitud no es válida.", "errors": errors}}
        ),
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.error(
        "request_failed error=%s",
        type(exc).__name__,
        exc_info=exc,
        extra={
            "request_id": getattr(request.state, "request_id", None),
            "correlation_id": getattr(request.state, "correlation_id", None),
            "method": request.method,
            "route": route_template(request.scope),
        },
    )
    return _error(500, "INTERNAL_ERROR", "Error interno del servicio de correo.")


DEFAULT_MAX_BODY_BYTES = 1_048_576


class BodySizeLimitMiddleware:
    """Reject bodies above ``MAX_BODY_BYTES`` with 413 before any handler parses them.

    Declared lengths are checked up front (the server enforces Content-Length framing);
    chunked bodies are buffered only up to the limit and then replayed.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        settings = getattr(scope["app"].state, "settings", None)
        limit = settings.max_body_bytes if settings else DEFAULT_MAX_BODY_BYTES
        declared = dict(scope.get("headers", ())).get(b"content-length")
        if declared is not None:
            if not declared.isdigit() or int(declared) > limit:
                await _error(413, "PAYLOAD_TOO_LARGE", "La solicitud excede el tamaño permitido.")(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                await self.app(scope, _replay([message], receive), send)
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > limit:
                await _error(413, "PAYLOAD_TOO_LARGE", "La solicitud excede el tamaño permitido.")(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        await self.app(scope, _replay([{"type": "http.request", "body": b"".join(chunks), "more_body": False}], receive), send)


def _replay(messages: list[dict], receive):
    pending = list(messages)

    async def replayed():
        return pending.pop(0) if pending else await receive()

    return replayed


app.add_middleware(BodySizeLimitMiddleware)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = safe_trace_id(request.headers.get("x-request-id")) or str(uuid.uuid4())
    correlation_id = safe_trace_id(request.headers.get("x-correlation-id")) or request_id
    request.state.request_id = request_id
    request.state.correlation_id = correlation_id
    started = time.perf_counter()
    with trace_scope(request_id=request_id, correlation_id=correlation_id):
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Correlation-ID"] = correlation_id
        if request.url.path not in {"/health", "/ready"}:
            logger.info(
                "request_completed",
                extra={
                    "method": request.method,
                    "route": route_template(request.scope),
                    "status": response.status_code,
                    "caller": getattr(request.state, "caller", None),
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
    return response


_ERROR_RESPONSES = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in {
        401: "Credencial interna ausente o inválida (`AUTH_REQUIRED`, `AUTH_INVALID`).",
        403: "El cliente no puede usar ese `sender_key` (`SENDER_FORBIDDEN`).",
        409: "Misma `idempotency_key` en curso (`IDEMPOTENCY_IN_PROGRESS`) o conflicto en Resend; reintentar.",
        413: "Cuerpo mayor que `MAX_BODY_BYTES` (`PAYLOAD_TOO_LARGE`).",
        422: "Payload inválido (`VALIDATION_ERROR`), `REPLY_TO_FORBIDDEN`, `IDEMPOTENCY_KEY_REUSED` o `PROVIDER_REQUEST_REJECTED`; no reintentar.",
        429: "Límite por cliente y remitente (`RATE_LIMITED`); respeta `Retry-After`.",
        502: "Resend no disponible (`PROVIDER_UNAVAILABLE`); reintentar con la misma clave.",
        503: "Configuración o almacén no disponible (`PROVIDER_NOT_CONFIGURED`, `PROVIDER_AUTH_FAILED`, `STORE_UNAVAILABLE`, `SENDER_NOT_CONFIGURED`).",
    }.items()
}


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["Health"], responses={503: {"model": ErrorResponse}})
async def ready(request: Request):
    settings = request.app.state.settings
    if not settings.resend_api_key or not settings.senders or not settings.clients:
        raise HTTPException(status_code=503, detail={"code": "NOT_READY", "message": "El proveedor de correo no está configurado."})
    if not await request.app.state.idempotency.ping():
        raise HTTPException(status_code=503, detail={"code": "STORE_UNAVAILABLE", "message": "El almacén de idempotencia no responde."})
    return {"status": "ready", "provider": "resend", "senders_configured": len(settings.senders)}


async def send_email(request: Request, payload: EmailSendRequest, identity: ClientIdentity) -> EmailSendResponse:
    authorize_sender(request, identity, payload.sender_key)
    await enforce_rate_limit(request, identity.client_id, payload.sender_key)
    started = time.perf_counter()
    audit = request.app.state.audit_logger
    try:
        result, duplicate = await request.app.state.email_service.send(identity.client_id, payload)
    except MailError as exc:
        audit.warning(
            "email_send_failed request_id=%s client_id=%s sender_key=%s code=%s provider_status=%s duration_ms=%s",
            request.state.request_id, identity.client_id, payload.sender_key, exc.code,
            getattr(exc, "provider_status", None), round((time.perf_counter() - started) * 1000, 2),
        )
        raise
    # Counts and ids only: recipients, subject and content never reach the logs.
    audit.info(
        "email_send_accepted request_id=%s client_id=%s sender_key=%s recipients=%s duplicate=%s message_id=%s duration_ms=%s",
        request.state.request_id, identity.client_id, payload.sender_key, len(payload.to), duplicate,
        result.message_id, round((time.perf_counter() - started) * 1000, 2),
    )
    return EmailSendResponse(
        success=result.success,
        status="accepted" if result.success else result.status,
        message_id=result.message_id,
        recipients=len(payload.to),
        provider=result.provider,
        duplicate=duplicate,
    )


@app.post("/api/v1/emails/send", response_model=EmailSendResponse, tags=["Emails"], responses=_ERROR_RESPONSES)
async def send_email_endpoint(request: Request, payload: EmailSendRequest, identity: InternalClient):
    """Envía un correo con el remitente `sender_key`. Idempotente por cliente e `idempotency_key`."""
    return await send_email(request, payload, identity)


@app.post(
    "/api/v1/webhooks/resend",
    tags=["Webhooks"],
    responses={
        400: {"model": ErrorResponse, "description": "`WEBHOOK_PAYLOAD_INVALID`"},
        401: {"model": ErrorResponse, "description": "`WEBHOOK_SIGNATURE_INVALID`"},
        413: {"model": ErrorResponse, "description": "`PAYLOAD_TOO_LARGE`"},
        503: {"model": ErrorResponse, "description": "`WEBHOOK_NOT_CONFIGURED`, `STORE_UNAVAILABLE` o `EVENT_NOT_DELIVERED`"},
    },
)
async def resend_webhook(request: Request):
    """Eventos de Resend firmados con Svix; deduplicados por `svix-id`."""
    return await handle_webhook(request)


@app.post("/mail", deprecated=True, response_model=EmailSendResponse, tags=["Legacy"], responses=_ERROR_RESPONSES)
async def legacy_mail(request: Request, payload: LegacyMailRequest, identity: InternalClient):
    """Forma camelCase de transición. Responde 404 salvo con `ENABLE_LEGACY_MAIL_ENDPOINT=true`."""
    if not request.app.state.settings.enable_legacy_mail_endpoint:
        raise HTTPException(status_code=404, detail={"code": "LEGACY_DISABLED", "message": "Ruta no disponible."})
    logger.warning("deprecated_endpoint path=/mail client_id=%s", identity.client_id)
    return await send_email(request, payload.to_send_request(), identity)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    schema.setdefault("components", {})["securitySchemes"] = {
        "bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "internal"}
    }
    for path, methods in schema.get("paths", {}).items():
        if path in {"/api/v1/emails/send", "/mail"}:
            for operation in methods.values():
                if isinstance(operation, dict):
                    operation["security"] = [{"bearerAuth": []}]
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
