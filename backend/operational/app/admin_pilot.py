"""Private, explicitly started Operational process for the administrative pilot."""

import os
import secrets
from functools import lru_cache

from fastapi import FastAPI, Header, HTTPException, Request
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.services.admin_writer import dispatch

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@lru_cache
def staging_engine():
    url = make_url(os.environ["ADMIN_STAGING_DATABASE_URL"])
    if url.drivername != "postgresql+psycopg" or not (url.database or "").startswith(
        "kf_admin_stage_"
    ):
        raise ValueError("dedicated database required")
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as conn:
        if (
            conn.exec_driver_sql("SELECT current_database()").scalar_one()
            != url.database
        ):
            raise ValueError("unexpected database")
    return engine


@app.post("/internal/admin/v1/{action}")
async def command(
    action: str, request: Request, x_internal_token: str = Header(default="")
):
    from starlette.concurrency import run_in_threadpool

    token = os.environ.get("ADMIN_PILOT_INTERNAL_TOKEN")
    if not token or not secrets.compare_digest(
        token.encode(), x_internal_token.encode()
    ):
        raise HTTPException(401, "Internal authentication required")
    try:
        body = await request.json()
        if not isinstance(body, dict) or body.keys() - {
            "revision",
            "expected",
            "snapshot",
        }:
            raise ValueError
        return await run_in_threadpool(
            lambda: dispatch(staging_engine(), action, **body)
        )
    except ValueError:
        raise HTTPException(409, "Administrative state conflict") from None
    except (KeyError, SQLAlchemyError):
        raise HTTPException(503, "Administrative store unavailable") from None
