"""Who a person of KronIAM is in KronFlow. Only the BFF asks, with its own credential."""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import engine
from app.core.security import internal_caller
from app.schemas.identity import ExternalSession
from app.services.admin_migrations import migrate
from app.services.identity_authority import Denied, external_session

router = APIRouter(prefix="/internal/identity/v1", tags=["Internal Identity"], dependencies=[Depends(internal_caller("bff"))])


@lru_cache
def store():
    """An installation without the BFF never gets this schema. A failure is not remembered."""
    migrate(engine)
    return engine


@router.post("/session")
def session(body: ExternalSession):
    try:
        return external_session(store(), body.issuer, body.subject, body.issued_at)
    except Denied:
        raise HTTPException(403, "Identity not authorized") from None
    except (KeyError, ValueError, SQLAlchemyError):
        raise HTTPException(503, "Identity context unavailable") from None
