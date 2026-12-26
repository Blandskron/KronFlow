"""The WhatsApp session of a company, as a person may see it. `tenant_lifecycle` keeps the durable part."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.services import tenant_lifecycle as lifecycle
from app.services.company_store import Refused

Status = Literal["disconnected", "connecting", "qr_pending", "connected", "pairing_required"]


class Transition(BaseModel):
    status: Status
    changed_at: AwareDatetime


class Diagnostics(BaseModel):
    status_changed_at: AwareDatetime
    recent_transitions: list[Transition] | None = Field(default=None, max_length=8)
    last_connected_at: AwareDatetime | None = None
    disconnect_cause: Literal[
        "signed_out", "invalid_session", "replaced_session", "provider_denied", "device_mismatch",
        "temporary", "startup_failed", "workspace_unavailable", "manual",
    ] | None = None
    retry_attempts: int = Field(ge=0, le=100)
    retry_limit: int = Field(ge=1, le=100)
    next_retry_at: AwareDatetime | None = None
    retry_exhausted: bool
    next_action: Literal["connect", "scan", "wait", "retry", "relink", "none"]
    qr_issued_at: AwareDatetime | None = None
    qr_expires_at: AwareDatetime | None = None


class WhatsAppSession(BaseModel):
    """Only these fields leave: anything else that the connector says stays inside."""

    status: Status
    qr: str | None = Field(default=None, max_length=32768)
    diagnostics: Diagnostics | None = None


def session(db, settings, tenant_id, operation, key):
    """`operation` is read, start or stop. Only a valid QR code is given, and only while it works."""
    if not settings.baileys_service_url:
        raise Refused(503, "WHATSAPP_DISABLED", "El conector de WhatsApp no está configurado.")
    runtime = lifecycle.runtime_for(db, tenant_id)
    if not runtime or runtime.status != "active":
        raise Refused(409, "WHATSAPP_WORKSPACE_NOT_READY", "Tu empresa todavía no está lista para WhatsApp. Reintenta en unos minutos.")
    try:
        lifecycle.enabled(settings)
        if operation == "read":
            found = lifecycle.connector(settings, tenant_id, "GET")
        else:
            found = lifecycle.submit(db, settings, tenant_id, key, lifecycle.Command(operation=operation))
        found = WhatsAppSession.model_validate(found)
    except (HTTPException, ValidationError):
        raise Refused(503, "WHATSAPP_UNAVAILABLE", "No pudimos contactar el conector de WhatsApp. Reintenta en unos segundos.") from None
    expires = found.diagnostics and found.diagnostics.qr_expires_at
    usable = found.status == "qr_pending" and expires and expires > datetime.now(UTC)
    if not usable or not (found.qr or "").startswith("data:image/png;base64,"):
        found.qr = None
    return found.model_dump(mode="json", exclude_none=True)
