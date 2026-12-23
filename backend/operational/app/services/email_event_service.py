"""Bounces, complaints and deliveries that Mail receives from its provider (MAIL-20).

The tenant comes only from the exact identifier of the email, recorded when it was sent. The address
is never used to look for it: two tenants may write to the same person.
"""

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.tenant_resolver import TenantContext, ensure_runtime_is_usable
from app.public_models.email_delivery import EmailDelivery
from app.public_models.tenant_runtime import TenantRuntime
from app.schemas.email_event import EmailEventIn
from app.services.campaign_service import ingest_channel_receipt
from app.services.tenant_data import bind_tenant_session
from app.tenant_models.action_outbox import ActionOutboxJob

RETENTION = timedelta(days=90)


def remember_email(db: Session, tenant: TenantContext, *, job_id: int, message_id: str | None, now: datetime) -> None:
    """Committed on its own: the provider already accepted the email, whatever happens to the job."""
    if not message_id:
        return
    db.execute(
        insert(EmailDelivery)
        .values(message_id=message_id[:220], auth_tenant_id=tenant.auth_tenant_id, outbox_job_id=job_id, created_at=now)
        .on_conflict_do_nothing(index_elements=["message_id"])
    )
    db.commit()


def forget_old_emails(db: Session, now: datetime) -> int:
    removed = db.execute(delete(EmailDelivery).where(EmailDelivery.created_at < now - RETENTION)).rowcount
    db.commit()
    return int(removed or 0)


def record_email_event(db: Session, event: EmailEventIn) -> str:
    sent = db.get(EmailDelivery, event.message_id)
    runtime = sent and db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == sent.auth_tenant_id))
    if not runtime:
        return "unknown"
    # A suspended tenant answers an error, so the provider tries again later.
    ensure_runtime_is_usable(runtime)
    tenant = TenantContext(
        runtime.auth_tenant_id, runtime.tenant_slug, runtime.schema_name, runtime.tenant_code, runtime.plan, runtime.status
    )
    bind_tenant_session(db, tenant.schema_name)
    result = ingest_channel_receipt(
        db,
        tenant,
        provider_account_id="resend",
        provider_event_id=event.event_id,
        event_type=event.event_type,
        provider_message_id=event.message_id,
        occurred_at=event.occurred_at,
        job=db.get(ActionOutboxJob, sent.outbox_job_id),
    )
    return "duplicate" if result["duplicate"] else "recorded"
