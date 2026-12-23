import base64
import binascii
import logging
import os
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("kronflow.mail")


class SenderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_address: str = Field(alias="from", min_length=3, max_length=320)
    # Default Reply-To. A request may replace it unless ``lock_reply_to`` is true.
    reply_to: str | None = Field(default=None, max_length=320)
    lock_reply_to: bool = False


class ClientConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=8, max_length=500)
    allowed_senders: list[str] = Field(min_length=1)
    active: bool = True


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_ignore_empty=True,
        secrets_dir=os.getenv("KRONFLOW_SETTINGS_DIR"),
    )

    app_env: str = "development"
    port: int = 8000
    log_level: str = "INFO"
    resend_api_key: str = ""
    resend_base_url: str = "https://api.resend.com"
    # Per HTTP attempt to Resend.
    resend_timeout_seconds: float = 5
    # Whole send, retries included. Must stay below the callers' timeouts
    # (auth EMAIL_TIMEOUT=10 s, operational WORKER_HTTP_TIMEOUT_SECONDS=15 s).
    resend_total_timeout_seconds: float = 8
    resend_webhook_secret: str = ""
    # Bounces and complaints go to Operational, which suppresses the contact. Empty: they are only logged.
    operational_service_url: str = ""
    operational_internal_token: str = ""
    email_senders_json: dict[str, SenderConfig] = Field(default_factory=dict)
    internal_clients_json: dict[str, ClientConfig] = Field(default_factory=dict)
    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60
    enable_legacy_mail_endpoint: bool = False
    redis_url: str = ""
    idempotency_ttl_seconds: int = 86_400
    # How long an in-flight send holds its idempotency key; must exceed the total timeout.
    idempotency_lock_seconds: int = 60
    webhook_dedup_ttl_seconds: int = 604_800
    max_body_bytes: int = 1_048_576

    @property
    def senders(self) -> dict[str, SenderConfig]:
        return self.email_senders_json

    @property
    def clients(self) -> dict[str, ClientConfig]:
        return self.internal_clients_json

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


class ConfigurationError(RuntimeError):
    pass


def _has_newline(value: str | None) -> bool:
    return bool(value) and ("\r" in value or "\n" in value)


def validate_runtime_settings(settings: Settings, *, production: bool | None = None) -> None:
    """Fail fast on configuration that would only break at send time.

    Messages name keys, never secret values.
    """
    is_production = settings.is_production if production is None else production
    if not settings.resend_base_url.lower().startswith("https://"):
        raise ConfigurationError("RESEND_BASE_URL debe usar https://.")
    if is_production:
        missing = [
            name
            for name, value in (
                ("RESEND_API_KEY", settings.resend_api_key),
                ("EMAIL_SENDERS_JSON", settings.senders),
                ("INTERNAL_CLIENTS_JSON", settings.clients),
                ("REDIS_URL", settings.redis_url),
            )
            if not value
        ]
        if missing:
            raise ConfigurationError(f"Configuración incompleta en producción: {', '.join(missing)}.")
    if settings.rate_limit_requests < 1 or settings.rate_limit_window_seconds < 1:
        raise ConfigurationError("RATE_LIMIT_REQUESTS y RATE_LIMIT_WINDOW_SECONDS deben ser positivos.")
    if settings.resend_timeout_seconds <= 0 or settings.resend_total_timeout_seconds <= 0:
        raise ConfigurationError("Los timeouts de Resend deben ser positivos.")
    if settings.idempotency_lock_seconds <= settings.resend_total_timeout_seconds:
        raise ConfigurationError("IDEMPOTENCY_LOCK_SECONDS debe superar RESEND_TOTAL_TIMEOUT_SECONDS.")
    if settings.idempotency_ttl_seconds < settings.idempotency_lock_seconds:
        raise ConfigurationError("IDEMPOTENCY_TTL_SECONDS debe ser mayor o igual que IDEMPOTENCY_LOCK_SECONDS.")
    if settings.max_body_bytes < 1024:
        raise ConfigurationError("MAX_BODY_BYTES debe ser al menos 1024.")
    for key, sender in settings.senders.items():
        if _has_newline(sender.from_address) or _has_newline(sender.reply_to):
            raise ConfigurationError(f"Configuración inválida para sender_key '{key}'.")
    seen_keys: dict[str, str] = {}
    for client_id, client in settings.clients.items():
        unknown = [sender for sender in client.allowed_senders if sender not in settings.senders]
        if unknown:
            raise ConfigurationError(
                f"El cliente '{client_id}' autoriza sender_key inexistentes: {', '.join(sorted(unknown))}."
            )
        if client.api_key in seen_keys:
            raise ConfigurationError(
                f"Los clientes '{seen_keys[client.api_key]}' y '{client_id}' comparten api_key."
            )
        seen_keys[client.api_key] = client_id
    if settings.operational_service_url and not settings.operational_internal_token:
        raise ConfigurationError("OPERATIONAL_SERVICE_URL requiere OPERATIONAL_INTERNAL_TOKEN.")
    if settings.resend_webhook_secret:
        try:
            base64.b64decode(settings.resend_webhook_secret.removeprefix("whsec_"), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ConfigurationError("RESEND_WEBHOOK_SECRET no tiene formato whsec_<base64>.") from exc


@lru_cache
def get_settings() -> Settings:
    try:
        settings = Settings()
    except ValidationError as exc:
        # Never log ``exc`` itself: pydantic echoes the input, which may contain API keys.
        fields = sorted({".".join(str(part) for part in error["loc"]) for error in exc.errors()})
        logger.error("configuration_invalid fields=%s", ",".join(fields))
        raise ConfigurationError("La configuración del servicio de correo es inválida.") from None
    try:
        validate_runtime_settings(settings)
    except ConfigurationError as exc:
        logger.error("configuration_invalid reason=%s", exc)
        raise
    return settings
