"""Domain errors and their single HTTP mapping.

Every error body keeps the historic envelope ``{"detail": {"code", "message"}}`` so
existing consumers (auth ``EmailGatewayBackend``, operational outbox worker) keep
parsing it. Status codes follow how those consumers decide to retry:

* 4xx except 408/409/429 -> the operational worker fails the job for good.
* 409, 429 and 5xx       -> the worker retries later.
"""

from fastapi import status


class MailError(Exception):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    code = "INTERNAL_ERROR"
    message = "Error interno del servicio de correo."

    def __init__(self, message: str | None = None, *, code: str | None = None, headers: dict[str, str] | None = None):
        self.message = message or self.message
        self.code = code or self.code
        self.headers = headers
        super().__init__(self.code)


class SenderNotConfigured(MailError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "SENDER_NOT_CONFIGURED"
    message = "El remitente no está configurado en el servicio de correo."


class ReplyToForbidden(MailError):
    status_code = 422
    code = "REPLY_TO_FORBIDDEN"
    message = "El remitente fija su reply_to y no admite otro."


class IdempotencyKeyReused(MailError):
    status_code = 422
    code = "IDEMPOTENCY_KEY_REUSED"
    message = "La idempotency_key ya se usó con otro contenido."


class IdempotencyInProgress(MailError):
    status_code = status.HTTP_409_CONFLICT
    code = "IDEMPOTENCY_IN_PROGRESS"
    message = "La operación ya está en proceso."


class StoreUnavailable(MailError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "STORE_UNAVAILABLE"
    message = "El almacén de idempotencia no está disponible."


class ProviderError(MailError):
    """Resend did not accept the message.

    ``definitely_not_sent`` is true only when Resend answered with a rejection, so a
    retry with the same idempotency key is always safe (Resend deduplicates it too).
    """

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "PROVIDER_UNAVAILABLE"
    message = "No fue posible procesar el correo."

    def __init__(
        self,
        code: str = "PROVIDER_UNAVAILABLE",
        *,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
        provider_status: int | None = None,
        retryable: bool = True,
    ):
        super().__init__(code=code)
        self.status_code = status_code
        self.provider_status = provider_status
        self.retryable = retryable
