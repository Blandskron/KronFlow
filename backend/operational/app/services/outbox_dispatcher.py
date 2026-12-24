"""Durable ActionOutbox worker dispatcher for campaigns, emails, HITL replies, webhooks, and notifications."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
from typing import Callable, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts import job_scope
from app.core.outbound import (
    OutboundBlocked,
    OutboundError,
    check_external_url,
    request_external,
    request_internal,
    resolve_public,
)
from app.core.tenant_resolver import TenantContext
from app.public_models.tenant_runtime import TenantRuntime
from app.services.action_outbox_service import (
    begin_outbox_execution,
    cancel_outbox_action,
    claim_next_outbox_jobs,
    complete_outbox_action,
    fail_outbox_action,
    outbox_ready,
    reconcile_unknown_outbox_action,
)
from app.services.ai_extensions_service import record_notification_receipt
from app.services.campaign_service import (
    issue_unsubscribe_token,
    promote_due_scheduled_campaigns,
    render_template_preview,
)
from app.services.consent_authorization_service import authorize_outbox_delivery
from app.services.email_event_service import remember_email
from app.services.post_v1_service import record_webhook_attempt
from app.services.team import INVITATION_ACTION, invitation_mail
from app.services.tenant_data import bind_tenant_session
from app.services.workflow_service import process_tenant_workflows
from app.tenant_models.action_outbox import ActionOutboxJob
from app.tenant_models.ai_extensions import ExternalNotificationDelivery
from app.tenant_models.campaigns import (
    Campaign,
    CampaignRecipient,
    DeliveryAttempt,
    TemplateVersion,
    TenantChannelConnection,
)
from app.tenant_models.operations import Cliente, Message
from app.tenant_models.post_v1 import WebhookDelivery, WebhookSubscription


logger = logging.getLogger("operational-worker")

SUPPORTED_ACTION_TYPES: tuple[str, ...] = (
    "campaign.delivery.send",
    "conversation.email.send",
    "conversation.human_reply.send",
    "webhook.deliver",
    "notification.external.send",
    INVITATION_ACTION,
)
_SAFE_MAIL_IDEM_RE = re.compile(r"^[A-Za-z0-9._:-]{8,200}$")


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("Dispatcher timestamps must include a time zone")
    return now.astimezone(timezone.utc)


def _safe_mail_idempotency_key(job_id: int, raw_key: str) -> str:
    if _SAFE_MAIL_IDEM_RE.fullmatch(raw_key):
        return raw_key
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
    return f"outbox:{job_id}:{digest}"


def _is_definitive_4xx(status_code: int | None) -> bool:
    return status_code is not None and 400 <= status_code < 500 and status_code not in (408, 409, 429)


@dataclass(frozen=True)
class TransportResult:
    status_code: int | None
    body: dict | None = None
    error: str | None = None
    definitely_not_sent: bool = False


class OutboxTransport(Protocol):
    def send_email(
        self,
        *,
        sender_key: str,
        to: list[str],
        subject: str,
        text: str,
        html: str | None,
        idempotency_key: str,
        reply_to: str | None = None,
    ) -> TransportResult:
        ...

    def send_whatsapp_human_reply(
        self,
        *,
        auth_tenant_id: int,
        phone: str,
        text: str,
        idempotency_key: str,
    ) -> TransportResult:
        ...

    def deliver_webhook(
        self,
        *,
        target_url: str,
        event_id: str,
        event_type: str,
        signature: str,
        payload: dict,
    ) -> TransportResult:
        ...


def validate_webhook_target_with_dns(url: str) -> None:
    """Refuse a destination before the job is marked as executing; the client checks it again."""
    host, port, _ = check_external_url(url)
    resolve_public(host, port)


class StdlibOutboxTransport:
    """Synchronous HTTP transport for the mail gateway, Baileys, and signed webhooks."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def can_send_email(self) -> bool:
        return bool(self.settings.mail_gateway_url.strip() and self.settings.mail_internal_api_key.strip())

    def can_send_whatsapp(self) -> bool:
        return bool(self.settings.baileys_service_url.strip() and self.settings.baileys_service_token.strip())

    def _post_json(self, url: str, payload: dict, headers: dict[str, str], *, external: bool = False) -> TransportResult:
        send = request_external if external else request_internal
        try:
            res = send("POST", url, headers=headers, payload=payload, timeout=self.settings.worker_http_timeout_seconds)
        except OutboundError as exc:
            return TransportResult(None, error=exc.code, definitely_not_sent=isinstance(exc, OutboundBlocked))
        body = res.json()
        return TransportResult(
            status_code=res.status,
            body=body if isinstance(body, dict) else None,
            error=None if res.ok else f"http_{res.status}",
            definitely_not_sent=300 <= res.status < 400,
        )

    def send_email(
        self,
        *,
        sender_key: str,
        to: list[str],
        subject: str,
        text: str,
        html: str | None,
        idempotency_key: str,
        reply_to: str | None = None,
    ) -> TransportResult:
        if not self.can_send_email():
            return TransportResult(None, error="mail_gateway_unconfigured", definitely_not_sent=True)
        url = f"{self.settings.mail_gateway_url.rstrip('/')}/api/v1/emails/send"
        body: dict = {
            "sender_key": sender_key,
            "to": to,
            "subject": subject.replace("\r", " ").replace("\n", " ")[:240],
            "text": text,
            "idempotency_key": idempotency_key,
        }
        if html:
            body["html"] = html
        if reply_to:
            body["reply_to"] = reply_to
        return self._post_json(
            url,
            body,
            {"Authorization": f"Bearer {self.settings.mail_internal_api_key.strip()}"},
        )

    def send_whatsapp_human_reply(
        self,
        *,
        auth_tenant_id: int,
        phone: str,
        text: str,
        idempotency_key: str,
    ) -> TransportResult:
        if not self.can_send_whatsapp():
            return TransportResult(None, error="baileys_unconfigured", definitely_not_sent=True)
        url = f"{self.settings.baileys_service_url.rstrip('/')}/internal/baileys/tenants/{auth_tenant_id}/messages"
        res = self._post_json(
            url,
            {"phone": phone, "text": text, "idempotency_key": idempotency_key},
            {"Authorization": f"Bearer {self.settings.baileys_service_token.strip()}"},
        )
        if res.status_code == 409 and isinstance(res.body, dict) and res.body.get("sent") is False:
            return TransportResult(
                status_code=409,
                body=res.body,
                error=str(res.body.get("error") or "http_409"),
                definitely_not_sent=True,
            )
        return res

    def deliver_webhook(
        self,
        *,
        target_url: str,
        event_id: str,
        event_type: str,
        signature: str,
        payload: dict,
    ) -> TransportResult:
        return self._post_json(
            target_url,
            {"event_id": event_id, "event_type": event_type, "payload": payload},
            {
                "X-KronFlow-Signature": signature,
                "X-KronFlow-Event-Id": event_id,
                "X-KronFlow-Event-Type": event_type,
                # Pre-rename aliases so existing receivers keep verifying deliveries.
                "X-Flowkron-Signature": signature,
                "X-Flowkron-Event-Id": event_id,
                "X-Flowkron-Event-Type": event_type,
            },
            external=True,
        )


def _transport_ready(transport: OutboxTransport, method_name: str) -> bool:
    checker = getattr(transport, method_name, None)
    if callable(checker):
        return bool(checker())
    return True


def _record_campaign_recipient_outcome(
    db: Session,
    tenant: TenantContext,
    *,
    recipient_id: int | None,
    job: ActionOutboxJob,
    provider: str,
    status_value: str,
    attempt_outcome: str | None,
    provider_message_id: str | None = None,
    error_code: str | None = None,
    now: datetime,
) -> None:
    if recipient_id is None:
        return
    bind_tenant_session(db, tenant.schema_name)
    rec = db.get(CampaignRecipient, recipient_id)
    if rec is None:
        return
    rec.status = status_value
    if provider_message_id is not None:
        rec.provider_message_id = provider_message_id
    rec.last_error = error_code[:120] if error_code else None
    rec.updated_at = now
    if attempt_outcome is not None:
        db.add(
            DeliveryAttempt(
                campaign_recipient_id=rec.id,
                attempt_number=job.attempts,
                idempotency_key=job.idempotency_key,
                provider=provider[:32],
                provider_message_id=provider_message_id,
                outcome=attempt_outcome,
                error_code=error_code[:64] if error_code else None,
                created_at=now,
            )
        )
    db.commit()


def _dispatch_campaign_delivery(
    db: Session,
    tenant: TenantContext,
    job: ActionOutboxJob,
    *,
    settings: Settings,
    transport: OutboxTransport,
    now: datetime,
) -> str:
    payload = job.payload or {}
    campaign_id = payload["campaign_id"]
    contact_point_id = payload["contact_point_id"]
    client_id = payload["client_id"]
    channel = payload["channel"]
    destination = payload["destination"]
    purpose = payload["purpose"]

    bind_tenant_session(db, tenant.schema_name)
    campaign = db.get(Campaign, campaign_id)
    recipient = db.scalar(
        select(CampaignRecipient).where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.contact_point_id == contact_point_id,
        )
    )
    recipient_id = recipient.id if recipient is not None else None
    conn = db.get(TenantChannelConnection, campaign.connection_id) if campaign else None

    if campaign is None or campaign.status == "cancelled":
        cancel_outbox_action(db, tenant, job.id, reason="campaign_cancelled", now=now)
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=(conn.provider if conn else "unknown"),
            status_value="suppressed", attempt_outcome=None, error_code="campaign_cancelled", now=now,
        )
        return "suppressed"

    if campaign.status != "running":
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error=f"campaign_{campaign.status}", retryable=True, retry_delay_seconds=60, now=now,
        )
        return "skipped"

    if conn is None or conn.status != "active" or not conn.verified:
        cancel_outbox_action(db, tenant, job.id, reason="connection_unavailable", now=now)
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=(conn.provider if conn else "unknown"),
            status_value="suppressed", attempt_outcome=None, error_code="connection_unavailable", now=now,
        )
        return "suppressed"

    if conn.provider == "stub" and not settings.worker_allow_stub_dispatch:
        fail_outbox_action(
            db, tenant, job.id, job.claim_token, error="stub_dispatch_disabled", retryable=False, now=now,
        )
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="failed", attempt_outcome="failed", error_code="stub_dispatch_disabled", now=now,
        )
        return "failed"

    if conn.provider == "resend" and not _transport_ready(transport, "can_send_email"):
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error="mail_gateway_unconfigured", retryable=True, retry_delay_seconds=60, now=now,
        )
        return "skipped"

    auth = authorize_outbox_delivery(
        db, tenant, job_id=job.id, claim_token=job.claim_token,
        client_id=client_id, channel=channel, destination=destination,
        purpose=purpose, point_active=True, point_verified=True, now=now,
    )
    if not auth.authorized:
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="suppressed", attempt_outcome=None, error_code=auth.reason, now=now,
        )
        return "suppressed"

    bind_tenant_session(db, tenant.schema_name)
    tv = db.get(TemplateVersion, campaign.template_version_id)
    client = db.get(Cliente, client_id)
    if tv is None:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error="template_missing", retryable=False, now=now)
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="failed", attempt_outcome="failed", error_code="template_missing", now=now,
        )
        return "failed"

    variables: dict[str, str] = {}
    if client is not None:
        if client.nombre:
            variables["name"] = client.nombre
        if client.email:
            variables["email"] = client.email
    declared = set(tv.declared_variables or [])
    if "unsubscribe_url" in declared and settings.public_api_base_url.strip():
        issued = issue_unsubscribe_token(
            db, tenant, channel=channel, destination=destination, purpose=purpose, client_id=client_id, now=now,
        )
        variables["unsubscribe_url"] = (
            f"{settings.public_api_base_url.rstrip('/')}/api/v1/public/channels/unsubscribe/{issued['token']}"
        )

    rendered = render_template_preview(tv, variables)

    if conn.provider == "stub":
        provider_msg_id = f"stub:{conn.provider}:c{campaign_id}:j{job.id}"
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=provider_msg_id,
            effect_payload={"provider": "stub", "stub": True, "destination": destination, "status": "accepted"},
            now=now,
        )
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="accepted", attempt_outcome="accepted", provider_message_id=provider_msg_id, now=now,
        )
        return "completed"

    res = transport.send_email(
        sender_key=settings.mail_sender_key,
        to=[destination],
        subject=rendered["subject"] or campaign.name,
        text=rendered["body_text"],
        html=rendered["body_html"],
        idempotency_key=_safe_mail_idempotency_key(job.id, job.idempotency_key),
        reply_to=conn.sender_address,
    )
    if res.status_code is not None and 200 <= res.status_code < 300:
        remember_email(db, tenant, job_id=job.id, message_id=(res.body or {}).get("message_id"), now=now)
        provider_msg_id = str((res.body or {}).get("message_id") or f"resend:c{campaign_id}:j{job.id}")
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=provider_msg_id,
            effect_payload={"provider": "resend", "destination": destination, "status": "accepted"},
            now=now,
        )
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="accepted", attempt_outcome="accepted", provider_message_id=provider_msg_id, now=now,
        )
        return "completed"

    if _is_definitive_4xx(res.status_code) or res.definitely_not_sent:
        err = res.error or f"http_{res.status_code}"
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        _record_campaign_recipient_outcome(
            db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
            status_value="failed", attempt_outcome="failed", error_code=err, now=now,
        )
        return "failed"

    err = res.error or (f"http_{res.status_code}" if res.status_code else "mail_timeout")
    fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
    _record_campaign_recipient_outcome(
        db, tenant, recipient_id=recipient_id, job=job, provider=conn.provider,
        status_value="unknown", attempt_outcome="unknown", error_code=err, now=now,
    )
    return "unknown"


def _dispatch_conversation_email(
    db: Session,
    tenant: TenantContext,
    job: ActionOutboxJob,
    *,
    settings: Settings,
    transport: OutboxTransport,
    now: datetime,
) -> str:
    payload = job.payload or {}
    connection_id = payload["connection_id"]
    to_email = payload["to"]
    subject = payload["subject"]
    body_text = payload["body_text"]

    runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant.auth_tenant_id))
    bind_tenant_session(db, tenant.schema_name)
    conn = db.get(TenantChannelConnection, connection_id)
    msg = db.scalar(
        select(Message).where(
            Message.connection_id == f"email:{connection_id}",
            Message.channel == "email",
            Message.external_message_id == job.idempotency_key,
        )
    )

    if (runtime is not None and runtime.status != "active") or conn is None or conn.status != "active" or not conn.verified:
        reason = "tenant_suspended" if (runtime and runtime.status != "active") else "connection_unavailable"
        cancel_outbox_action(db, tenant, job.id, reason=reason, now=now)
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.delivery_status = "failed"
                db.commit()
        return "suppressed"

    if conn.provider == "stub" and not settings.worker_allow_stub_dispatch:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error="stub_dispatch_disabled", retryable=False, now=now)
        return "failed"

    if conn.provider == "resend" and not _transport_ready(transport, "can_send_email"):
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error="mail_gateway_unconfigured", retryable=True, retry_delay_seconds=60, now=now,
        )
        return "skipped"

    begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)

    if conn.provider == "stub":
        provider_msg_id = f"stub:email:j{job.id}"
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=provider_msg_id,
            effect_payload={"provider": "stub", "stub": True, "to": to_email},
            now=now,
        )
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.provider_message_id = provider_msg_id
                m.delivery_status = "sent"
                db.commit()
        return "completed"

    res = transport.send_email(
        sender_key=settings.mail_sender_key,
        to=[to_email],
        subject=subject,
        text=body_text,
        html=None,
        idempotency_key=_safe_mail_idempotency_key(job.id, job.idempotency_key),
        reply_to=conn.sender_address,
    )
    if res.status_code is not None and 200 <= res.status_code < 300:
        remember_email(db, tenant, job_id=job.id, message_id=(res.body or {}).get("message_id"), now=now)
        provider_msg_id = str((res.body or {}).get("message_id") or f"resend:email:j{job.id}")
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=provider_msg_id,
            effect_payload={"provider": "resend", "to": to_email},
            now=now,
        )
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.provider_message_id = provider_msg_id
                m.delivery_status = "sent"
                db.commit()
        return "completed"

    err = res.error or (f"http_{res.status_code}" if res.status_code else "mail_timeout")
    if _is_definitive_4xx(res.status_code) or res.definitely_not_sent:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.delivery_status = "failed"
                db.commit()
        return "failed"

    fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
    return "unknown"


def _dispatch_human_reply(
    db: Session,
    tenant: TenantContext,
    job: ActionOutboxJob,
    *,
    transport: OutboxTransport,
    now: datetime,
) -> str:
    payload = job.payload or {}
    conversation_id = payload["conversation_id"]
    session_id = str(payload["session_id"])
    channel = payload.get("channel") or "whatsapp"
    body = payload["body"]

    raw_key = job.idempotency_key.removeprefix(f"conv:{conversation_id}:")
    external_id = f"human:{conversation_id}:{raw_key}"

    runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant.auth_tenant_id))
    bind_tenant_session(db, tenant.schema_name)
    msg = db.scalar(
        select(Message).where(
            Message.connection_id == "default",
            Message.channel == channel,
            Message.external_message_id == external_id,
        )
    )

    if runtime is not None and runtime.status != "active":
        cancel_outbox_action(db, tenant, job.id, reason="tenant_suspended", now=now)
        return "suppressed"

    if channel == "webchat":
        begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
        ref = f"webchat:msg:{msg.id if msg is not None else job.id}"
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=ref,
            effect_payload={"channel": "webchat", "status": "delivered"},
            now=now,
        )
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.delivery_status = "delivered"
                db.commit()
        return "completed"

    if channel == "whatsapp":
        consent_ok = db.scalar(select(Cliente.consentimiento_datos).where(Cliente.whatsapp_id == session_id))
        if consent_ok is not True:
            cancel_outbox_action(db, tenant, job.id, reason="consent_withdrawn", now=now)
            if msg is not None:
                bind_tenant_session(db, tenant.schema_name)
                m = db.get(Message, msg.id)
                if m is not None:
                    m.delivery_status = "failed"
                    db.commit()
            return "suppressed"
    else:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=f"unsupported_channel:{channel}", retryable=False, now=now)
        return "failed"

    if not _transport_ready(transport, "can_send_whatsapp"):
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error="baileys_unconfigured", retryable=True, retry_delay_seconds=60, now=now,
        )
        return "skipped"

    begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
    res = transport.send_whatsapp_human_reply(
        auth_tenant_id=tenant.auth_tenant_id,
        phone=session_id,
        text=body,
        idempotency_key=job.idempotency_key,
    )
    if res.status_code is not None and 200 <= res.status_code < 300:
        provider_msg_id = (res.body or {}).get("provider_message_id")
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=str(provider_msg_id) if provider_msg_id else None,
            effect_payload={"channel": channel, "status": "sent"},
            now=now,
        )
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                if provider_msg_id:
                    m.provider_message_id = str(provider_msg_id)
                m.delivery_status = "sent"
                db.commit()
        return "completed"

    err = res.error or (f"http_{res.status_code}" if res.status_code else "whatsapp_timeout")
    if res.definitely_not_sent:
        is_retryable = bool(isinstance(res.body, dict) and res.body.get("retryable") is True)
        if is_retryable:
            fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
            reconcile_unknown_outbox_action(
                db, tenant, job.id, verified_applied=False, retry_delay_seconds=30, now=now,
            )
            return "retried"
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.delivery_status = "failed"
                db.commit()
        return "failed"

    if _is_definitive_4xx(res.status_code):
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        if msg is not None:
            bind_tenant_session(db, tenant.schema_name)
            m = db.get(Message, msg.id)
            if m is not None:
                m.delivery_status = "failed"
                db.commit()
        return "failed"

    fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
    return "unknown"


def _dispatch_webhook_delivery(
    db: Session,
    tenant: TenantContext,
    job: ActionOutboxJob,
    *,
    transport: OutboxTransport,
    now: datetime,
) -> str:
    bind_tenant_session(db, tenant.schema_name)
    delivery = db.scalar(select(WebhookDelivery).where(WebhookDelivery.outbox_job_id == job.id))
    if delivery is None:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error="webhook_delivery_missing", retryable=False, now=now)
        return "failed"
    sub = db.get(WebhookSubscription, delivery.subscription_id)
    if sub is None or not sub.is_active:
        cancel_outbox_action(db, tenant, job.id, reason="subscription_inactive", now=now)
        return "suppressed"

    try:
        validate_webhook_target_with_dns(sub.target_url)
    except OutboundBlocked as exc:
        err = exc.code
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        record_webhook_attempt(db, tenant, delivery.id, http_status=None, error=err, now=now)
        return "failed"

    begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
    res = transport.deliver_webhook(
        target_url=sub.target_url,
        event_id=delivery.event_id,
        event_type=delivery.event_type,
        signature=delivery.signature,
        payload=delivery.payload,
    )
    updated_delivery = record_webhook_attempt(
        db, tenant, delivery.id, http_status=res.status_code, error=res.error, now=now,
    )

    if res.status_code is not None and 200 <= res.status_code < 300:
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=f"http:{res.status_code}",
            effect_payload={"http_status": res.status_code, "delivery_id": delivery.id},
            now=now,
        )
        return "completed"

    err = res.error or (f"http_{res.status_code}" if res.status_code else "webhook_timeout")
    if updated_delivery["status"] == "dead_letter" or _is_definitive_4xx(res.status_code) or res.definitely_not_sent:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        return "failed"

    if res.status_code is not None and res.status_code in (408, 429, 500, 502, 503, 504):
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
        backoff = min(300, 30 * (2 ** max(0, job.attempts - 1)))
        reconcile_unknown_outbox_action(
            db, tenant, job.id, verified_applied=False, retry_delay_seconds=backoff, now=now,
        )
        return "retried"

    fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
    return "unknown"


def _dispatch_external_notification(
    db: Session,
    tenant: TenantContext,
    job: ActionOutboxJob,
    *,
    settings: Settings,
    transport: OutboxTransport,
    now: datetime,
) -> str:
    bind_tenant_session(db, tenant.schema_name)
    delivery = db.scalar(
        select(ExternalNotificationDelivery).where(ExternalNotificationDelivery.outbox_job_id == job.id)
    )
    if delivery is None:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error="notification_missing", retryable=False, now=now)
        return "failed"

    if delivery.channel == "webhook_stub":
        if not settings.worker_allow_stub_dispatch:
            fail_outbox_action(db, tenant, job.id, job.claim_token, error="stub_dispatch_disabled", retryable=False, now=now)
            record_notification_receipt(db, tenant, delivery.id, status_value="failed", now=now)
            return "failed"
        begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
        ref = f"stub:notif:{delivery.id}"
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=ref, effect_payload={"stub": True, "channel": "webhook_stub"}, now=now,
        )
        record_notification_receipt(db, tenant, delivery.id, status_value="delivered", receipt_ref=ref, now=now)
        return "completed"

    if delivery.channel != "email":
        fail_outbox_action(db, tenant, job.id, job.claim_token, error="unsupported_channel", retryable=False, now=now)
        record_notification_receipt(db, tenant, delivery.id, status_value="failed", now=now)
        return "failed"

    if not _transport_ready(transport, "can_send_email"):
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error="mail_gateway_unconfigured", retryable=True, retry_delay_seconds=60, now=now,
        )
        return "skipped"

    begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
    subject = f"[KronFlow] {delivery.event_type}"
    text = json.dumps(delivery.payload or {}, ensure_ascii=False)
    res = transport.send_email(
        sender_key=settings.mail_sender_key,
        to=[delivery.recipient],
        subject=subject,
        text=text,
        html=None,
        idempotency_key=_safe_mail_idempotency_key(job.id, job.idempotency_key),
    )
    if res.status_code is not None and 200 <= res.status_code < 300:
        ref = str((res.body or {}).get("message_id") or f"notif:{delivery.id}")
        complete_outbox_action(
            db, tenant, job.id, job.claim_token,
            effect_reference=ref, effect_payload={"channel": "email", "recipient": delivery.recipient}, now=now,
        )
        record_notification_receipt(db, tenant, delivery.id, status_value="delivered", receipt_ref=ref, now=now)
        return "completed"

    err = res.error or (f"http_{res.status_code}" if res.status_code else "mail_timeout")
    if _is_definitive_4xx(res.status_code) or res.definitely_not_sent:
        fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=False, now=now)
        record_notification_receipt(db, tenant, delivery.id, status_value="failed", now=now)
        return "failed"

    fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=True, now=now)
    return "unknown"


def _dispatch_invitation(
    db: Session, tenant: TenantContext, job: ActionOutboxJob, *, settings: Settings, transport: OutboxTransport, now: datetime,
) -> str:
    payload = dict(job.payload or {})
    mail = invitation_mail(db.get_bind(), payload)
    if mail is None:
        cancel_outbox_action(db, tenant, job.id, reason="invitation_closed", now=now)
        outcome = "suppressed"
    elif not _transport_ready(transport, "can_send_email"):
        fail_outbox_action(
            db, tenant, job.id, job.claim_token,
            error="mail_gateway_unconfigured", retryable=True, retry_delay_seconds=60, now=now,
        )
        if job.attempts < job.max_attempts:
            return "skipped"
        outcome = "failed"
    else:
        begin_outbox_execution(db, tenant, job.id, job.claim_token, now=now)
        res = transport.send_email(
            sender_key=settings.mail_sender_key, to=[payload["to"]], subject=mail[0], text=mail[1], html=None,
            idempotency_key=_safe_mail_idempotency_key(job.id, job.idempotency_key),
        )
        if res.status_code is not None and 200 <= res.status_code < 300:
            reference = str((res.body or {}).get("message_id") or f"invitation:{payload['invitation_id']}")
            complete_outbox_action(db, tenant, job.id, job.claim_token, effect_reference=reference, now=now)
            outcome = "completed"
        else:
            final = _is_definitive_4xx(res.status_code) or res.definitely_not_sent
            err = res.error or (f"http_{res.status_code}" if res.status_code else "mail_timeout")
            fail_outbox_action(db, tenant, job.id, job.claim_token, error=err, retryable=not final, now=now)
            outcome = "failed" if final else "unknown"
    # The link has done its work: whoever reads this table later cannot use it.
    bind_tenant_session(db, tenant.schema_name)
    db.get(ActionOutboxJob, job.id).payload = {**payload, "link": ""}
    db.commit()
    return outcome


def dispatch_tenant_outbox_batch(
    db: Session,
    tenant: TenantContext,
    *,
    settings: Settings,
    transport: OutboxTransport,
    limit: int = 20,
    lease_seconds: int = 120,
    now: datetime | None = None,
    on_progress: Callable[[], None] = lambda: None,
) -> dict:
    """Promote scheduled campaigns and process one batch of outbox jobs for a tenant."""
    current = _utc_now(now)
    promoted = promote_due_scheduled_campaigns(db, tenant, now=current)
    claimed = claim_next_outbox_jobs(
        db,
        tenant,
        action_types=SUPPORTED_ACTION_TYPES,
        limit=limit,
        lease_seconds=lease_seconds,
        now=current,
    )
    counts = {
        "promoted_campaigns": promoted,
        "claimed": len(claimed),
        "completed": 0,
        "suppressed": 0,
        "retried": 0,
        "skipped": 0,
        "failed": 0,
        "unknown": 0,
    }
    for job in claimed:
        on_progress()
        job_id, action_type = job.id, job.action_type
        with job_scope(job.correlation_id, tenant.auth_tenant_id):
            outcome = _dispatch_job(db, tenant, job, settings=settings, transport=transport, now=current)
            logger.info("outbox_job id=%s action=%s outcome=%s", job_id, action_type, outcome)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _dispatch_job(db: Session, tenant: TenantContext, job: ActionOutboxJob, *, settings: Settings, transport: OutboxTransport, now: datetime) -> str:
    if job.action_type == "campaign.delivery.send":
        return _dispatch_campaign_delivery(db, tenant, job, settings=settings, transport=transport, now=now)
    if job.action_type == "conversation.email.send":
        return _dispatch_conversation_email(db, tenant, job, settings=settings, transport=transport, now=now)
    if job.action_type == "conversation.human_reply.send":
        return _dispatch_human_reply(db, tenant, job, transport=transport, now=now)
    if job.action_type == "webhook.deliver":
        return _dispatch_webhook_delivery(db, tenant, job, transport=transport, now=now)
    if job.action_type == INVITATION_ACTION:
        return _dispatch_invitation(db, tenant, job, settings=settings, transport=transport, now=now)
    if job.action_type == "notification.external.send":
        return _dispatch_external_notification(db, tenant, job, settings=settings, transport=transport, now=now)
    fail_outbox_action(db, tenant, job.id, job.claim_token, error="unsupported_action_type", retryable=False, now=now)
    return "failed"


def run_worker_cycle(
    session_factory,
    *,
    settings: Settings,
    transport: OutboxTransport | None = None,
    now: datetime | None = None,
    on_progress: Callable[[], None] = lambda: None,
) -> dict:
    """Iterate active tenant runtimes fairly, isolating transactions and errors per tenant."""
    current = _utc_now(now)
    active_transport = transport or StdlibOutboxTransport(settings)
    summary = {
        "tenants_checked": 0,
        "tenants_failed": 0,
        "promoted_campaigns": 0,
        "workflow_runs_started": 0,
        "workflow_runs_resumed": 0,
        "claimed": 0,
        "completed": 0,
        "suppressed": 0,
        "retried": 0,
        "skipped": 0,
        "failed": 0,
        "unknown": 0,
    }

    with session_factory() as db:
        runtimes = list(
            db.scalars(
                select(TenantRuntime)
                .where(TenantRuntime.status == "active")
                .order_by(TenantRuntime.auth_tenant_id.asc())
            ).all()
        )
        tenants = [
            TenantContext(
                auth_tenant_id=rt.auth_tenant_id,
                tenant_slug=rt.tenant_slug,
                schema_name=rt.schema_name,
                tenant_code=rt.tenant_code,
                plan=rt.plan,
                status=rt.status,
            )
            for rt in runtimes
        ]

    for tenant in tenants:
        summary["tenants_checked"] += 1
        on_progress()
        try:
            with session_factory() as tenant_db:
                wf_res = process_tenant_workflows(tenant_db, tenant, now=current)
                summary["workflow_runs_started"] += wf_res["runs_started"]
                summary["workflow_runs_resumed"] += wf_res["runs_resumed"]
                if not outbox_ready(tenant_db, tenant):
                    continue
                res = dispatch_tenant_outbox_batch(
                    tenant_db,
                    tenant,
                    settings=settings,
                    transport=active_transport,
                    limit=settings.worker_batch_size,
                    lease_seconds=settings.worker_lease_seconds,
                    now=current,
                    on_progress=on_progress,
                )
                for key in ("promoted_campaigns", "claimed", "completed", "suppressed", "retried", "skipped", "failed", "unknown"):
                    summary[key] += res[key]
        except Exception:
            summary["tenants_failed"] += 1
            logger.exception("worker_tenant_cycle_failed auth_tenant_id=%s schema=%s", tenant.auth_tenant_id, tenant.schema_name)

    return summary
