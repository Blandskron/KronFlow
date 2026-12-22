"""Private, explicitly started Operational process for tenants, memberships and roles."""

import os
import secrets
from functools import lru_cache

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from app.services import identity_authority as identity
from app.services.admin_migrations import product_engine, require_current
from app.services.admin_writer import Pending, change, dispatch, lookup, settle

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@lru_cache
def staging_engine():
    engine = product_engine()
    require_current(engine)
    return engine


def authenticate(supplied):
    token = os.environ.get("ADMIN_PILOT_INTERNAL_TOKEN")
    if not token or not secrets.compare_digest(token.encode(), supplied.encode()):
        raise HTTPException(401, "Internal authentication required")


@app.post("/internal/admin/v1/{action}")
async def command(
    action: str, request: Request, x_internal_token: str = Header(default="")
):
    from starlette.concurrency import run_in_threadpool

    authenticate(x_internal_token)
    try:
        body = await request.json()
        operation, fields = {
            "change": (change, {"change_id", "items"}),
            "settle": (settle, {"change_id", "commit"}),
            "lookup": (lookup, {"memberships", "tenants"}),
        }.get(action, (None, {"revision", "expected", "snapshot"}))
        if not isinstance(body, dict) or body.keys() - fields:
            raise ValueError
        if operation is None:
            return await run_in_threadpool(
                lambda: dispatch(staging_engine(), action, **body)
            )
        return await run_in_threadpool(lambda: operation(staging_engine(), **body))
    except Pending as error:
        return JSONResponse({"pending": error.ids}, status_code=409)
    except (TypeError, ValueError):
        raise HTTPException(409, "Administrative state conflict") from None
    except (KeyError, SQLAlchemyError):
        raise HTTPException(503, "Administrative store unavailable") from None


class AuthAuthority(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    actor_id: int = Field(gt=0, lt=2**63)
    issued_at: float | None = None


class ExternalSession(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    issuer: str = Field(min_length=1, max_length=255)
    subject: str = Field(min_length=1, max_length=255)
    issued_at: float


class ExternalSubject(ExternalSession):
    tenant_id: int = Field(gt=0, lt=2**63)


def decide(operation, *args):
    try:
        return operation(staging_engine(), *args)
    except identity.Denied:
        raise HTTPException(403, "Identity not authorized") from None
    except (KeyError, ValueError, SQLAlchemyError):
        raise HTTPException(503, "Identity context unavailable") from None


@app.post("/internal/identity/v1/auth")
def auth_authority(body: AuthAuthority, x_internal_token: str = Header(default="")):
    authenticate(x_internal_token)
    decide(identity.check_auth, body.actor_id, body.issued_at)
    return {"authority": "auth"}


@app.post("/internal/identity/v1/context")
def external_context(body: ExternalSubject, x_internal_token: str = Header(default="")):
    authenticate(x_internal_token)
    return decide(
        identity.external_context, body.issuer, body.subject, body.tenant_id, body.issued_at
    )


@app.post("/internal/identity/v1/session")
def external_session(body: ExternalSession, x_internal_token: str = Header(default="")):
    authenticate(x_internal_token)
    return decide(identity.external_session, body.issuer, body.subject, body.issued_at)
