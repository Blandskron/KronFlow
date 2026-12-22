"""Private product API for the public contact facade. Never receives browser credentials."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, ValidationError
from sqlalchemy import delete, func, select, text

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import require_internal_token
from app.public_models.landing_message import LandingMessage as Message

router = APIRouter(
    prefix="/internal/landing", dependencies=[Depends(require_internal_token)]
)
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


class Record(Form):
    id: int = Field(gt=0)
    created_at: AwareDatetime
    status: Literal["new", "reviewed", "archived"]


def require(ok, code=409):
    if not ok:
        raise HTTPException(code, "Contact operation rejected")


def rows(db):
    return [
        Record.model_validate(m, from_attributes=True)
        for m in db.scalars(select(Message).order_by(Message.id))
    ]


def transfer(db, action, data):
    # Only a frozen, bounded installation can move a complete snapshot.
    require(
        not db.scalar(
            select(Message.id)
            .where(Message.delivery.in_(["pending", "uncertain"]))
            .limit(1)
        )
    )
    require((db.scalar(select(func.count()).select_from(Message)) or 0) <= 500)
    if action == "snapshot":
        return {"rows": rows(db)}
    records = [Record.model_validate(row) for row in data["rows"]]
    require(len(records) <= 500 and len({r.id for r in records}) == len(records))
    current = rows(db)
    if action == "load":
        require(not current or current == records)
        if not current:
            db.add_all(
                [Message(**r.model_dump(), delivery="historical") for r in records]
            )
            db.flush()
        require(rows(db) == records)
    else:
        require(action == "clear" and current == records)
        db.execute(delete(Message))
    return {"count": len(records)}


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
    # Preserve imported IDs without advancing or reusing a legacy identity sequence.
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
    if action in {"snapshot", "load", "clear"}:
        require(settings.contact_mode == "paused", 503)
        return transfer(db, action, data)
    require(settings.contact_mode == "product", 503)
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


@router.post("/{action}", include_in_schema=False)
def contact(
    action: str,
    data: dict,
    response: Response,
    x_contact_token: str = Header(default=""),
    db=Depends(get_db),
    settings=Depends(get_settings),
):
    token = settings.contact_internal_token
    require(
        token and secrets.compare_digest(token.encode(), x_contact_token.encode()), 403
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        with db.begin():
            return jsonable_encoder(execute(db, action, data, settings))
    except (ValueError, ValidationError, KeyError, TypeError, AttributeError):
        raise HTTPException(422, "Invalid contact request") from None


def deliver_contact(factory, settings, transport):
    if settings.contact_mode != "product" or not settings.contact_notify_to:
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
