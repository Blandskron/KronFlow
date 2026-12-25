from functools import lru_cache
import json
import os
import re
from typing import Annotated, List

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.external_identity import validate_settings


class Settings(BaseSettings):
    product_privacy_token: str = ""
    # "paused" refuses new messages while the operator restores or moves them.
    contact_mode: str = "product"
    contact_notify_to: str = ""
    contact_retention_days: int = Field(default=180, ge=1)
    # Messages of the public site per client address and minute.
    contact_rate_limit_per_minute: int = Field(default=5, ge=1)
    contact_internal_token: str = ""
    app_name: str = "KronFlow Operational Service"
    environment: str = "local"
    debug: bool = True

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/kronflow_auth"
    database_schema: str = "operational"
    database_grant_role: str = ""
    cors_allowed_origins: Annotated[List[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:4200", "http://localhost:8080"]
    )

    metrics_enabled: bool = True
    # One credential per pair of services. The ones received may hold two, separated by a space,
    # while a rotation is in progress.
    internal_token: str = ""  # Received from Auth.
    agent_caller_token: str = ""  # Received from Agent.
    baileys_internal_token: str = ""  # Received from Baileys.
    mail_caller_token: str = ""  # Received from Mail.
    bff_caller_token: str = ""  # Received from the BFF. Only for the context of a session.
    operator_token: str = ""  # Metrics and maintenance.
    agent_service_token: str = ""  # Sent to Agent.
    baileys_service_token: str = ""  # Sent to Baileys.
    jwt_public_key: str = ""
    jwt_public_key_path: str = ""
    jwt_algorithm: str = "RS256"
    jwt_audience: str = "kronflow"
    jwt_issuer: str = "kronflow-auth"
    # Accepted (never emitted) until tokens minted before the KronFlow rename expire.
    jwt_legacy_issuers: Annotated[List[str], NoDecode] = Field(default_factory=lambda: ["flowkron-auth-service"])
    jwt_legacy_audiences: Annotated[List[str], NoDecode] = Field(default_factory=lambda: ["flowkron"])

    # KronIAM. Disabled by default; Compose enables it, next to Auth until Auth is removed.
    external_identity_enabled: bool = False
    external_identity_issuer: str = ""
    external_identity_introspection_url: str = ""
    # Names, separated by commas, that may be called over HTTP inside a private network.
    external_identity_private_hosts: str = ""
    external_identity_resource: str = ""
    # The only organization of KronIAM whose people may enter. It never says which tenant.
    external_identity_organization: str = ""
    external_identity_client_id: str = ""
    external_identity_client_secret: SecretStr = SecretStr("")
    external_identity_max_token_seconds: int = Field(default=600, gt=0, le=3600)
    # Whoever first signs in with this verified email administers the installation. Only once.
    initial_admin_email: str = ""
    # Origin of the CRM, for the links of the invitations.
    app_public_url: str = ""
    default_page_size: int = 50
    max_page_size: int = 200
    tenant_migration_version: str = "tenant_schema_v22"
    ingest_rate_limit_per_minute: int = 120
    # Requests per credential of an integration (leads, MCP and voice).
    credential_rate_limit_per_minute: int = Field(default=600, ge=1)
    # Proxies in front of this service that set X-Forwarded-For. 0 ignores the header.
    trusted_proxy_count: int = Field(default=0, ge=0)
    redis_url: str = ""
    # Redis where auth writes JWT revocation markers (PRV-007). Empty: use redis_url.
    jwt_revocation_redis_url: str = ""
    jwt_revocation_required: bool = False
    app_encryption_keys: str = ""
    app_blind_index_key: str = ""
    attachment_storage_dir: str = ""
    agent_core_url: str = ""

    mail_gateway_url: str = ""
    mail_internal_api_key: str = ""
    mail_sender_key: str = "kronflow"
    baileys_service_url: str = ""
    tenant_lifecycle_purge_token: str = ""
    tenant_lifecycle_enabled: bool = True
    tenant_lifecycle_paused: bool = False
    tenant_lifecycle_demo: bool = False
    worker_poll_interval_seconds: float = 2.0
    worker_batch_size: int = 20
    worker_lease_seconds: int = 120
    worker_http_timeout_seconds: float = 15.0
    worker_allow_stub_dispatch: bool = True
    public_api_base_url: str = ""
    # Anonymous submissions per form and client IP per minute (FK-28 public forms).
    public_form_rate_limit_per_minute: int = 10

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        secrets_dir=os.getenv("KRONFLOW_SETTINGS_DIR"),
        extra="ignore",
        hide_input_in_errors=True,
    )

    @field_validator("cors_allowed_origins", "jwt_legacy_issuers", "jwt_legacy_audiences", mode="before")
    @classmethod
    def split_origins(cls, value):
        if isinstance(value, (list, tuple, set)):
            return [str(origin).strip() for origin in value if str(origin).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    parsed = []
                if isinstance(parsed, list):
                    return [str(origin).strip() for origin in parsed if str(origin).strip()]
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if isinstance(value, str) and value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @field_validator("database_schema")
    @classmethod
    def validate_database_schema(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError("DATABASE_SCHEMA must be a valid PostgreSQL identifier.")
        return value

    @model_validator(mode="after")
    def check_external_identity(self):
        validate_settings(self)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
