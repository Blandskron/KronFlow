"""The preferences of a person in KronFlow. After an erasure nobody writes them again."""

import hashlib
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, text, update

from app.public_models.product_privacy import ProductAudit, ProductErasure, ProductProfile

FIELDS = {"display_name", "phone", "timezone", "locale"}


def check(condition, code=409):
    if not condition:
        raise HTTPException(code, "Privacy operation rejected")


def one_at_a_time(db):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('product-privacy'))"))


def write(db, user_id, revision, fields):
    """`revision` is the one that the caller saw, 0 for the first time, when every field is needed."""
    one_at_a_time(db)
    check(not db.get(ProductErasure, user_id), 410)
    profile = db.get(ProductProfile, user_id)
    check(revision == (profile.revision if profile else 0))
    check(set(fields) <= FIELDS and all(isinstance(value, str) for value in fields.values()), 422)
    if not profile:
        check(set(fields) == FIELDS, 422)
        # The picture lives in `product_media`; these columns are of versions before it.
        profile = ProductProfile(user_id=user_id, revision=0, avatar_digest=hashlib.sha256(b"").hexdigest())
        db.add(profile)
    for name, value in fields.items():
        setattr(profile, name, value)
    profile.revision += 1


def erase(db, user_id):
    """Repeatable. The old audit rows stay, without the person."""
    if not db.get(ProductErasure, user_id):
        db.add(ProductErasure(user_id=user_id, erased_at=datetime.now(UTC)))
        db.flush()
    db.execute(delete(ProductProfile).where(ProductProfile.user_id == user_id))
    db.execute(update(ProductAudit).where(ProductAudit.user_id == user_id).values(user_id=None, details={}))
