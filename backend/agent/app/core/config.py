from functools import lru_cache
import json
import os
from typing import Annotated, List, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.external_identity import validate_settings


class Settings(BaseSettings):
    app_name: str = "KronFlow Agent"
    environment: str = "local"
    debug: bool = True
    database_url: str = "sqlite:///./kronflow_agent_core.db"
    database_schema: str = "agent_core"
    persistence_mode: str = "operational"
    allow_local_db_bootstrap: bool = False
    operational_service_url: str = "http://operational:8001"
    cors_allowed_origins: Annotated[List[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:4200", "http://localhost:8080"]
    )
    # One credential per pair of services. The ones received may hold two, separated by a space,
    # while a rotation is in progress.
    internal_token: str = ""  # Sent to Operational.
    operational_caller_token: str = ""  # Received from Operational.
    baileys_internal_token: str = ""  # Received from Baileys.
    operator_token: str = ""  # Metrics.
    metrics_enabled: bool = True
    jwt_public_key: str = ""
    jwt_public_key_path: str = ""
    jwt_algorithm: str = "RS256"
    jwt_audience: str = "kronflow"
    jwt_issuer: str = "kronflow-auth"
    # Accepted (never emitted) until tokens minted before the KronFlow rename expire.
    jwt_legacy_issuers: Annotated[List[str], NoDecode] = Field(default_factory=lambda: ["flowkron-auth-service"])
    jwt_legacy_audiences: Annotated[List[str], NoDecode] = Field(default_factory=lambda: ["flowkron"])
    redis_url: str = ""
    jwt_revocation_required: bool = False
    # KronIAM pilot. Disabled by default, and Compose does not enable it: Auth is the only authority.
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
    external_identity_context_url: str = ""
    external_identity_context_token: SecretStr = SecretStr("")
    external_identity_max_token_seconds: int = Field(default=600, gt=0, le=3600)
    allow_insecure_tenant_header: bool = False
    max_upload_bytes: int = 5_242_880
    allowed_upload_extensions: Annotated[List[str], NoDecode] = Field(
        default_factory=lambda: [".pdf", ".docx", ".csv", ".txt", ".md"]
    )
    low_confidence_threshold: float = Field(default=0.35, ge=0, le=1)
    chat_provider: Literal["auto", "groq", "local"] = "auto"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-20b"
    chat_input_max_chars: int = Field(default=12000, gt=0)
    chat_completion_max_tokens: int = Field(default=2000, gt=0)
    chat_completion_temperature: float = 0.3
    chat_completion_timeout_seconds: int = 60

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        secrets_dir=os.getenv("KRONFLOW_SETTINGS_DIR"),
        extra="ignore",
        hide_input_in_errors=True,
    )

    @field_validator("cors_allowed_origins", "allowed_upload_extensions", "jwt_legacy_issuers", "jwt_legacy_audiences", mode="before")
    @classmethod
    def split_list(cls, value):
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    parsed = []
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if isinstance(value, str) and value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @model_validator(mode="after")
    def check_external_identity(self):
        validate_settings(self)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
