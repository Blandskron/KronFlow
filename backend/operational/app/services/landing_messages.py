"""The messages of the public site: their receipt, their notice to the team, their copy and their removal."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select, text

from app.public_models.landing_message import LandingMessage as Message

EXPORT = (
    "id",
    "name",
    "email",
    "company",
    "phone",
    "message",
    "privacy_notice_version",
    "status",
    "created_at",
)


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    phone: str = Field(default="", max_length=32)
    company: str = Field(default="", max_length=120)
    message: str = Field(min_length=1, max_length=2000)
    accept_terms: bool
    privacy_notice_version: str = Field(min_length=1, max_length=64)
    ip_address: str | None = None
    user_agent: str = ""


def require(ok, code=409):
    if not ok:
        raise HTTPException(code, "Contact operation rejected")


def submit(db, data, settings):
    key = hashlib.sha256(UUID(data["key"]).bytes).hexdigest()
    form = Form.model_validate(data["form"])
    require(form.accept_terms and "@" in form.email, 422)
    existing = db.scalar(select(Message).where(Message.submission == key))
    if existing:
        require(
            all(
                getattr(existing, k) == v
                for k, v in form.model_dump(
                    exclude={"ip_address", "user_agent"}
                ).items()
            )
        )
        return {"id": existing.id, "created_at": existing.created_at}
    # Above the numbers that the messages of versions before KronIAM had.
    identifier = secrets.randbelow(2**52) + 2**52
    item = Message(
        **form.model_dump(),
        id=identifier,
        submission=key,
        status="new",
        created_at=datetime.now(UTC),
        delivery="pending" if settings.contact_notify_to else "disabled",
    )
    db.add(item)
    return {"id": item.id, "created_at": item.created_at}


def execute(db, action, data, settings):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('landing-contact'))"))
    require(settings.contact_mode != "paused", 503)
    if action == "submit":
        return submit(db, data, settings)
    if action == "retain":
        cutoff = datetime.fromisoformat(data["before"])
        require(cutoff.tzinfo and cutoff <= datetime.now(UTC), 422)
        return {
            "deleted": db.execute(
                delete(Message).where(Message.created_at < cutoff)
            ).rowcount
        }
    email = data["email"].strip().lower()
    require(email and action in {"export", "erase"}, 422)
    match = func.lower(Message.email) == email
    if action == "erase":
        return {
            "email": email,
            "deleted": db.execute(delete(Message).where(match)).rowcount,
        }
    items = [
        {k: getattr(row, k) for k in EXPORT}
        for row in db.scalars(
            select(Message).where(match).order_by(Message.created_at.desc())
        )
    ]
    return {"email": email, "count": len(items), "items": items}


def deliver_contact(factory, settings, transport):
    if settings.contact_mode == "paused" or not settings.contact_notify_to:
        return
    with factory() as db, db.begin():
        item = db.scalar(
            select(Message)
            .where(
                Message.delivery == "pending", Message.available_at <= datetime.now(UTC)
            )
            .order_by(Message.available_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not item:
            return
        # Mail carries no customer data. An ambiguous delivery requires reconciliation.
        result = transport.send_email(
            sender_key=settings.mail_sender_key,
            to=[settings.contact_notify_to],
            subject="Nuevo contacto de KronFlow",
            text=f"Solicitud de contacto recibida. Referencia {item.id}.",
            html=None,
            idempotency_key=f"landing-{item.submission}",
        )
        if result.status_code and 200 <= result.status_code < 300:
            item.delivery = "sent"
        elif result.definitely_not_sent:
            item.available_at = datetime.now(UTC) + timedelta(minutes=5)
        else:
            item.delivery = "uncertain"
