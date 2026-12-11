import asyncio
import logging
import random
import time

import httpx

from .config import Settings
from .email import EmailMessage, EmailProvider, EmailResult
from .errors import ProviderError

logger = logging.getLogger("kronflow.mail.provider")

MAX_ATTEMPTS = 3
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Resend 400/422: the message itself is invalid -> the caller must not retry.
_REJECTED_STATUS = {400, 422}
# Resend 401/403: our API key or domain setup is wrong -> fix config, then retry.
_AUTH_STATUS = {401, 403}

__all__ = ["ProviderError", "ResendEmailProvider"]


def _backoff(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            pass
    return (2**attempt) * 0.2 + random.uniform(0, 0.1)


class ResendEmailProvider(EmailProvider):
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client
        self._owns_client = client is None

    async def send(self, message: EmailMessage) -> EmailResult:
        if not self.settings.resend_api_key:
            raise ProviderError("PROVIDER_NOT_CONFIGURED", status_code=503)
        payload = {
            "from": message.sender,
            "to": message.recipients,
            "subject": message.subject,
            "html": message.html,
            "text": message.text,
        }
        if message.reply_to:
            payload["reply_to"] = message.reply_to
        payload = {key: value for key, value in payload.items() if value is not None}
        headers = {
            "Authorization": f"Bearer {self.settings.resend_api_key}",
            "Content-Type": "application/json",
            "Idempotency-Key": message.idempotency_key,
        }
        client = self.client or httpx.AsyncClient(base_url=self.settings.resend_base_url.rstrip("/"))
        deadline = time.monotonic() + self.settings.resend_total_timeout_seconds
        last_status: int | None = None
        try:
            for attempt in range(MAX_ATTEMPTS):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                timeout = min(self.settings.resend_timeout_seconds, remaining)
                try:
                    response = await client.post("/emails", headers=headers, json=payload, timeout=timeout)
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    logger.warning("provider_attempt_failed attempt=%s error=%s", attempt + 1, type(exc).__name__)
                    delay = _backoff(attempt, None)
                else:
                    if response.is_success:
                        try:
                            message_id = response.json().get("id")
                        except (ValueError, AttributeError):
                            # Accepted (2xx) even if the body is unexpected: never resend.
                            message_id = None
                        return EmailResult(True, "resend", message_id, "accepted")
                    last_status = response.status_code
                    logger.warning("provider_attempt_failed attempt=%s provider_status=%s", attempt + 1, last_status)
                    if last_status in _REJECTED_STATUS:
                        raise ProviderError(
                            "PROVIDER_REQUEST_REJECTED", status_code=422, provider_status=last_status, retryable=False
                        )
                    if last_status in _AUTH_STATUS:
                        raise ProviderError("PROVIDER_AUTH_FAILED", status_code=503, provider_status=last_status)
                    if last_status == 409:
                        # Resend saw the same Idempotency-Key in flight or with another payload.
                        raise ProviderError("PROVIDER_IDEMPOTENCY_CONFLICT", status_code=409, provider_status=last_status)
                    if last_status not in _RETRYABLE_STATUS:
                        raise ProviderError("PROVIDER_UNAVAILABLE", provider_status=last_status)
                    delay = _backoff(attempt, response.headers.get("retry-after"))
                if attempt == MAX_ATTEMPTS - 1 or time.monotonic() + delay >= deadline:
                    break
                await asyncio.sleep(delay)
            raise ProviderError("PROVIDER_UNAVAILABLE", provider_status=last_status)
        finally:
            if self._owns_client:
                await client.aclose()
