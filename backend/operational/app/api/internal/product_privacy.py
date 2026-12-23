"""Private product data boundary. The authenticated facade determines subject and tenant."""

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import delete, select, text, update

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import internal_caller
from app.public_models.product_privacy import (
    ProductProfile as Profile,
    ProductErasure as Erasure,
    ProductAudit as Audit,
)

router = APIRouter(
    prefix="/internal/product-privacy", dependencies=[Depends(internal_caller("auth"))]
)
FIELDS = ("display_name", "phone", "timezone", "locale")
EVENTS = {
    "tenant_created",
    "tenant_owner_assigned",
    "invitation_sent",
    "invitation_accepted",
    "invitation_expired",
    "invitation_revoked",
    "role_changed",
    "member_role_changed",
    "member_removed",
    "member_changed",
}
DETAILS = {"action", "role_id", "membership_id", "invitation_id", "revoked"}


def check(condition, code=409):
    if not condition:
        raise HTTPException(code, "Privacy operation rejected")


def serialize(profile):
    raw = profile.avatar or b""
    check(profile.avatar_digest == hashlib.sha256(raw).hexdigest(), 503)
    return {
        **{k: getattr(profile, k) for k in FIELDS},
        "user_id": profile.user_id,
        "avatar": base64.b64encode(raw).decode(),
        "avatar_digest": profile.avatar_digest,
        "revision": profile.revision,
    }


def erase(db, uid):
    if not db.get(Erasure, uid):
        db.add(Erasure(user_id=uid, erased_at=datetime.now(UTC)))
        db.flush()
    db.execute(delete(Profile).where(Profile.user_id == uid))
    db.execute(
        update(Audit).where(Audit.user_id == uid).values(user_id=None, details={})
    )
    return {"erased": True}


def audit(db, data):
    tenant = int(data["tenant_id"])
    check(tenant > 0 and len(data["events"]) <= 500, 422)
    cutoff = datetime.now(UTC) - timedelta(days=365)
    result = []
    for entry in data["events"]:
        event = entry["event"]
        check(event in EVENTS and entry["tenant_id"] == tenant, 403)
        created = datetime.fromisoformat(entry["created_at"])
        check(created.tzinfo, 422)
        if created < cutoff:
            continue
        row = db.get(Audit, entry["id"])
        uid = entry["user_id"]
        if not row:
            if uid and db.get(Erasure, uid):
                uid = None
            details = {
                k: v
                for k, v in entry["details"].items()
                if uid and k in DETAILS and isinstance(v, (int, bool, str))
            }
            row = Audit(
                id=entry["id"],
                tenant_id=tenant,
                user_id=uid,
                event=event,
                created_at=created,
                details=details,
            )
            db.add(row)
            db.flush()
        check(
            row.tenant_id == tenant
            and row.event == event
            and row.created_at == created,
            403,
        )
        result.append(
            {
                "id": row.id,
                "tenant": tenant,
                "user": row.user_id,
                "event": row.event,
                "created_at": row.created_at,
                "ip_address": None,
                "metadata": row.details,
            }
        )
    return {"events": result}


def execute(db, action, data):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('product-privacy'))"))
    if action == "audit":
        return audit(db, data)
    if action == "retain":
        count = db.execute(
            delete(Audit).where(
                Audit.created_at < datetime.now(UTC) - timedelta(days=365)
            )
        ).rowcount
        return {"deleted": count}
    if action == "erasures":
        return {"users": list(db.scalars(select(Erasure.user_id)))}
    uid = int(data["user_id"])
    check(uid > 0, 422)
    if action == "erase":
        return erase(db, uid)
    check(not db.get(Erasure, uid), 410)
    if action == "export":
        cutoff = datetime.now(UTC) - timedelta(days=365)
        logs = db.scalars(
            select(Audit)
            .where(Audit.user_id == uid, Audit.created_at >= cutoff)
            .order_by(Audit.created_at.desc())
            .limit(200)
        )
        return {
            "events": [
                dict(
                    id=e.id,
                    event=e.event,
                    tenant_id=e.tenant_id,
                    created_at=e.created_at,
                )
                for e in logs
            ]
        }
    profile = db.get(Profile, uid)
    if action == "read":
        return {"profile": serialize(profile) if profile else None}
    check(action == "write", 404)
    check(data["revision"] == (profile.revision if profile else 0))
    fields = data["fields"]
    check(
        set(fields) <= set(FIELDS) and all(isinstance(v, str) for v in fields.values()),
        422,
    )
    if not profile:
        check(set(fields) == set(FIELDS), 422)
        profile = Profile(
            user_id=uid, revision=0, avatar_digest=hashlib.sha256(b"").hexdigest()
        )
        db.add(profile)
    for k, v in fields.items():
        setattr(profile, k, v)
    if "avatar" in data:
        raw = base64.b64decode(data["avatar"], validate=True)
        check(
            len(raw) <= 3 * 1024 * 1024
            and (not raw or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")),
            422,
        )
        check(data["avatar_digest"] == hashlib.sha256(raw).hexdigest(), 422)
        profile.avatar = raw or None
        profile.avatar_digest = data["avatar_digest"]
    profile.revision += 1
    return {"profile": serialize(profile)}


@router.post("/{action}", include_in_schema=False)
def privacy(
    action: str,
    data: dict,
    response: Response,
    x_privacy_token: str = Header(default=""),
    db=Depends(get_db),
    settings=Depends(get_settings),
):
    token = settings.product_privacy_token
    check(
        token
        and token not in settings.internal_token.split()
        and secrets.compare_digest(token.encode(), x_privacy_token.encode()),
        403,
    )
    response.headers["Cache-Control"] = "no-store"
    try:
        with db.begin():
            return execute(db, action, data)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        raise HTTPException(422, "Invalid privacy request") from None
