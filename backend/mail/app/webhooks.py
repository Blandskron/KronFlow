import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import time
from collections import OrderedDict
from typing import Protocol

from fastapi import HTTPException, Request, status

from .errors import StoreUnavailable

logger = logging.getLogger("kronflow.mail.webhooks")

# Kept from the pre-rename "email-gateway" so deduplication survives the upgrade.
REDIS_KEY_PREFIX = "email-gateway:webhook:"
SIGNATURE_TOLERANCE_SECONDS = 300
_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9_.:-]")


class WebhookEventStore(Protocol):
    async def mark_if_new(self, event_id: str) -> bool:
        ...


class MemoryWebhookEventStore:
    def __init__(self, max_entries: int = 10_000):
        self.max_entries = max(100, int(max_entries))
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._lock = asyncio.Lock()

    async def mark_if_new(self, event_id: str) -> bool:
        async with self._lock:
            if event_id in self._seen:
                self._seen.move_to_end(event_id)
                return False
            self._seen[event_id] = None
            while len(self._seen) > self.max_entries:
                self._seen.popitem(last=False)
            return True


class RedisWebhookEventStore:
    def __init__(self, redis_url: str, ttl_seconds: int = 604_800, redis_client=None):
        if redis_client is not None:
            self.redis = redis_client
        else:
            from redis.asyncio import Redis

            self.redis = Redis.from_url(redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
        self.ttl_seconds = max(60, int(ttl_seconds))

    async def mark_if_new(self, event_id: str) -> bool:
        from redis.exceptions import RedisError

        try:
            return bool(await self.redis.set(f"{REDIS_KEY_PREFIX}{event_id}", "1", nx=True, ex=self.ttl_seconds))
        except (RedisError, OSError) as exc:
            raise StoreUnavailable("El almacén de deduplicación no está disponible.") from exc

    async def close(self) -> None:
        await self.redis.aclose()


def build_webhook_event_store(
    redis_url: str,
    *,
    ttl_seconds: int = 604_800,
    allow_memory_fallback: bool = True,
) -> WebhookEventStore:
    if redis_url:
        return RedisWebhookEventStore(redis_url, ttl_seconds=ttl_seconds)
    if not allow_memory_fallback:
        raise RuntimeError("REDIS_URL is required for distributed webhook deduplication in production")
    return MemoryWebhookEventStore()


def verify_resend_signature(
    body: bytes,
    secret: str,
    svix_id: str | None,
    timestamp: str | None,
    signature: str | None,
    *,
    now: float | None = None,
) -> bool:
    """Svix scheme used by Resend: base64(HMAC-SHA256(secret, "{id}.{ts}.{body}"))."""
    if not secret or not svix_id or not timestamp or not signature:
        return False
    try:
        current = time.time() if now is None else now
        if abs(current - int(timestamp)) > SIGNATURE_TOLERANCE_SECONDS:
            return False
        signing_secret = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
        signed = f"{svix_id}.{timestamp}.".encode() + body
        expected = base64.b64encode(hmac.new(signing_secret, signed, hashlib.sha256).digest()).decode()
        return any(
            hmac.compare_digest(value.removeprefix("v1,").encode(), expected.encode())
            for value in signature.split(" ")
            if value.startswith("v1,")
        )
    except (ValueError, TypeError, binascii.Error):
        return False


def _label(value: object, limit: int = 64) -> str:
    """Log-safe rendering of provider-controlled strings."""
    return _SAFE_LABEL_RE.sub("_", str(value))[:limit] if value else "-"


async def handle_webhook(request: Request) -> dict:
    secret = request.app.state.settings.resend_webhook_secret
    if not secret:
        # Resend retries non-2xx answers, so nothing is lost while the secret is missing.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "WEBHOOK_NOT_CONFIGURED", "message": "Webhook no configurado."},
        )
    body = await request.body()
    event_id = request.headers.get("svix-id", "")
    if not _EVENT_ID_RE.fullmatch(event_id) or not verify_resend_signature(
        body,
        secret,
        event_id,
        request.headers.get("svix-timestamp"),
        request.headers.get("svix-signature"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "WEBHOOK_SIGNATURE_INVALID", "message": "Firma inválida."},
        )
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "WEBHOOK_PAYLOAD_INVALID", "message": "Payload inválido."},
        )
    if not await request.app.state.webhook_store.mark_if_new(event_id):
        return {"success": True, "duplicate": True}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    # Event type and provider message id only: recipients and content stay out of logs.
    request.app.state.audit_logger.info(
        "resend_webhook event_id=%s event_type=%s message_id=%s",
        _label(event_id, 128),
        _label(payload.get("type")),
        _label(data.get("email_id")),
    )
    return {"success": True, "duplicate": False}
