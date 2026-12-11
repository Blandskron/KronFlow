import asyncio
import hashlib
import json
import logging
from contextlib import suppress

from .config import SenderConfig, Settings
from .email import EmailMessage, EmailProvider, EmailResult
from .errors import (
    IdempotencyInProgress,
    IdempotencyKeyReused,
    ReplyToForbidden,
    SenderNotConfigured,
)
from .idempotency import COMPLETED, IdempotencyStore
from .models import EmailSendRequest

logger = logging.getLogger("kronflow.mail.service")

# How long a duplicate request waits for the first one to finish before answering 409.
_IN_PROGRESS_POLLS = 10
_IN_PROGRESS_POLL_SECONDS = 0.05


def request_fingerprint(request: EmailSendRequest) -> str:
    """Stable hash of everything that defines the message (never logged or returned)."""
    canonical = json.dumps(
        {
            "sender_key": request.sender_key,
            "to": [str(item).lower() for item in request.to],
            "subject": request.subject,
            "html": request.html,
            "text": request.text,
            "reply_to": str(request.reply_to).lower() if request.reply_to else None,
        },
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_reply_to(sender: SenderConfig, requested: str | None) -> str | None:
    """The sender's reply_to is a default; a request may replace it unless the sender locks it."""
    if not requested:
        return sender.reply_to
    if sender.lock_reply_to and sender.reply_to and requested.lower() != sender.reply_to.lower():
        raise ReplyToForbidden()
    return requested


class EmailService:
    def __init__(self, settings: Settings, provider: EmailProvider, idempotency: IdempotencyStore):
        self.settings = settings
        self.provider = provider
        self.idempotency = idempotency

    def resolve_sender(self, sender_key: str) -> SenderConfig:
        sender = self.settings.senders.get(sender_key)
        if sender is None:
            # Startup validation makes this unreachable unless config drifts at runtime.
            raise SenderNotConfigured()
        return sender

    async def _wait_for_result(self, client_id: str, key: str, fingerprint: str) -> EmailResult:
        for _ in range(_IN_PROGRESS_POLLS):
            await asyncio.sleep(_IN_PROGRESS_POLL_SECONDS)
            record = await self.idempotency.get(client_id, key)
            if record is None:
                break
            if record.fingerprint and record.fingerprint != fingerprint:
                raise IdempotencyKeyReused()
            if record.state == COMPLETED and record.result is not None:
                return record.result
        raise IdempotencyInProgress(headers={"Retry-After": "2"})

    async def send(self, client_id: str, request: EmailSendRequest) -> tuple[EmailResult, bool]:
        sender = self.resolve_sender(request.sender_key)
        reply_to = resolve_reply_to(sender, str(request.reply_to) if request.reply_to else None)
        fingerprint = request_fingerprint(request)
        key = request.idempotency_key

        record, owned = await self.idempotency.reserve(client_id, key, fingerprint)
        if not owned:
            if record.fingerprint and record.fingerprint != fingerprint:
                raise IdempotencyKeyReused()
            if record.state == COMPLETED and record.result is not None:
                return record.result, True
            return await self._wait_for_result(client_id, key, fingerprint), True

        message = EmailMessage(
            sender=sender.from_address,
            recipients=[str(item) for item in request.to],
            subject=request.subject,
            html=request.html,
            text=request.text,
            reply_to=reply_to,
            idempotency_key=f"{client_id}:{key}",
        )
        try:
            result = await self.provider.send(message)
        except BaseException:
            # Free the key so the caller can retry; Resend deduplicates the same key anyway.
            with suppress(Exception):
                await self.idempotency.release(client_id, key, record)
            raise
        try:
            await self.idempotency.complete(client_id, key, fingerprint, result)
        except Exception:  # noqa: BLE001 - any store failure; the send already happened
            # The message is already accepted: report success. A retry reaches Resend with
            # the same Idempotency-Key inside its 24 h window, so it cannot send twice.
            logger.warning("idempotency_complete_failed client_id=%s", client_id)
        return result, False
