"""Product-owned tenant commands. Local effects and receipts share one transaction."""

import hashlib
import http.client
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.json_logs import trace_headers
from app.core.tenant_resolver import TenantContext, sanitize_schema_name
from app.public_models.lifecycle_job import LifecycleJob as Job
from app.public_models.tenant_runtime import TenantRuntime
from app.schemas.tenant import TenantProvisionRequest, TenantRuntimeResponse
from app.services.demo_seed_service import seed_demo_workspace
from app.services.tenant_provisioning_service import (
    _lock_runtime_transition,
    provision_tenant,
    purge_tenant_schema,
    rotate_ingest_key,
    set_tenant_status,
)

logger = logging.getLogger(__name__)
CONNECTOR = {"start", "stop"}


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal[
        "provision", "suspend", "activate", "rotate", "demo", "start", "stop", "purge"
    ]
    slug: str | None = Field(default=None, min_length=1, max_length=120)
    plan: Literal["free", "starter", "pro", "enterprise"] | None = None
    pending_purge_at: AwareDatetime | None = None
    purge_after: AwareDatetime | None = None


def check(condition, status=409):
    if not condition:
        raise HTTPException(
            status_code=status, detail="Tenant lifecycle precondition failed"
        )


def enabled(settings):
    check(
        settings.tenant_lifecycle_enabled and not settings.tenant_lifecycle_paused, 503
    )


def runtime_for(db, tenant_id):
    runtime = db.scalar(
        select(TenantRuntime)
        .where(TenantRuntime.auth_tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    )
    if runtime:
        check(runtime.schema_name == sanitize_schema_name(runtime.schema_name))
    return runtime


def snapshot(runtime):
    return TenantRuntimeResponse.model_validate(runtime).model_dump(mode="json")


def connector(settings, tenant_id, method):
    base = urlsplit(settings.baileys_service_url)
    check(
        base.scheme in {"http", "https"}
        and base.hostname
        and settings.baileys_internal_token,
        503,
    )
    transport = (
        http.client.HTTPSConnection
        if base.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = transport(
        base.hostname, base.port, timeout=settings.worker_http_timeout_seconds
    )
    try:
        path = f"{base.path.rstrip('/')}/internal/baileys/tenants/{tenant_id}/session"
        conn.request(
            method,
            path,
            headers={**trace_headers(), "Authorization": f"Bearer {settings.baileys_internal_token}"},
        )
        response = conn.getresponse()
        check(response.status == 200, 503)
        result = json.loads(response.read(2_000_000))
        check(
            isinstance(result, dict)
            and result.get("status")
            in {
                "disconnected",
                "connecting",
                "qr_pending",
                "connected",
                "pairing_required",
            },
            503,
        )
        return result
    except (ValueError, OSError, http.client.HTTPException):
        raise HTTPException(status_code=503, detail="Connector unavailable") from None
    finally:
        conn.close()


def finish(job, state="done"):
    job.state = state
    job.completed_at = datetime.now(UTC)


def reconcile_connector(db, job, settings):
    """Observe before retrying a remote operation whose response might have been lost."""
    runtime = runtime_for(db, job.tenant_id)
    start = job.operation == "start"
    if start and (not runtime or runtime.status != "active"):
        finish(job, "superseded")
        return None
    job.attempts += 1
    try:
        # An idle GET may omit a persisted session after a connector restart.
        if not start and job.attempts == 1:
            data = connector(settings, job.tenant_id, "DELETE")
        else:
            data = connector(settings, job.tenant_id, "GET")
            if start == (data["status"] == "disconnected"):
                data = connector(settings, job.tenant_id, "POST" if start else "DELETE")
        check((data["status"] != "disconnected") == start, 503)
    except HTTPException:
        job.available_at = datetime.now(UTC) + timedelta(
            seconds=min(300, 2 ** min(job.attempts, 9))
        )
        return None
    finish(job)
    return data


def retry_connectors(factory, settings, on_progress=lambda: None):
    if not settings.tenant_lifecycle_enabled or settings.tenant_lifecycle_paused:
        return 0
    with factory() as db:
        due = db.execute(
            select(Job.id, Job.tenant_id)
            .where(
                Job.operation.in_(CONNECTOR | {"suspend"}),
                Job.state == "pending",
                Job.available_at <= datetime.now(UTC),
            )
            .order_by(Job.available_at, Job.id)
            .limit(settings.worker_batch_size)
        ).all()
    completed = 0
    for job_id, tenant_id in due:
        on_progress()
        try:
            with factory() as db, db.begin():
                _lock_runtime_transition(db, tenant_id)
                job = db.get(Job, job_id, with_for_update=True)
                if (
                    job
                    and job.state == "pending"
                    and job.available_at <= datetime.now(UTC)
                ):
                    reconcile_connector(db, job, settings)
                    completed += int(job.state == "done")
        except Exception:
            logger.error("lifecycle dispatch failed job_id=%s", job_id)
    return completed


def replay(job, runtime):
    op = job.operation
    check(job.state != "superseded")
    if op == "purge":
        return {"purged": True, "auth_tenant_id": job.tenant_id}
    if op == "suspend" and not runtime:
        return {"status": "suspended"}
    check(runtime and runtime.status == ("suspended" if op == "suspend" else "active"))
    if op == "rotate":
        # A replay never rotates again or discloses a previously delivered secret.
        raise HTTPException(409, "Rotation already applied")
    if op == "provision":
        return {"runtime": snapshot(runtime), "created": False, "ingest_key": None}
    if op == "demo":
        return {"seeded": False, "already_populated": True, "counts": {}}
    return snapshot(runtime)


def apply_local(db, tenant_id, cmd, runtime):
    op = cmd.operation
    if op == "provision":
        check(cmd.slug and cmd.plan, 422)
        check(
            not runtime or runtime.status in {"pending", "active", "provision_failed"}
        )
        request = TenantProvisionRequest(
            auth_tenant_id=tenant_id, tenant_slug=cmd.slug, plan=cmd.plan
        )
        runtime, key, created = provision_tenant(db, request)
        if runtime.plan != cmd.plan:
            runtime.plan = cmd.plan
            db.commit()
        return {"runtime": snapshot(runtime), "ingest_key": key, "created": created}
    if op == "suspend" and not runtime:
        return {"status": "suspended"}
    check(runtime, 404)
    if op in {"suspend", "activate"}:
        target = "suspended" if op == "suspend" else "active"
        if op == "activate":
            check(runtime.status in {"active", "suspended"} and runtime.provisioned_at)
        if runtime.status != target:
            runtime = set_tenant_status(db, tenant_id, target)
        return snapshot(runtime)
    if op == "purge":
        check(
            runtime.status == "suspended"
            and cmd.pending_purge_at
            and cmd.purge_after
            and cmd.pending_purge_at < cmd.purge_after <= datetime.now(UTC)
        )
        return purge_tenant_schema(db, tenant_id)
    check(runtime.status == "active")
    if op == "rotate":
        runtime, key = rotate_ingest_key(db, tenant_id)
        return {"tenant_code": runtime.tenant_code, "ingest_key": key}
    check(op == "demo")
    return seed_demo_workspace(
        db,
        TenantContext(
            auth_tenant_id=tenant_id,
            schema_name=runtime.schema_name,
            tenant_slug=runtime.tenant_slug,
            tenant_code=runtime.tenant_code,
            plan=runtime.plan,
            status=runtime.status,
        ),
    )


def submit(db, settings, tenant_id, key, cmd):
    enabled(settings)
    check(tenant_id > 0 and key and len(key) <= 200, 422)
    op = cmd.operation
    check(op != "demo" or settings.tenant_lifecycle_demo, 403)
    key_digest = hashlib.sha256(key.encode()).hexdigest()
    fingerprint = hashlib.sha256(cmd.model_dump_json().encode()).hexdigest()
    _lock_runtime_transition(db, tenant_id)
    runtime = runtime_for(db, tenant_id)
    job = db.scalar(
        select(Job)
        .where(
            Job.tenant_id == tenant_id,
            Job.operation == op,
            Job.key_digest == key_digest,
        )
        .with_for_update()
    )
    if job:
        check(job.request_digest == fingerprint and job.state != "superseded")
        if op == "provision":
            check(runtime and runtime.plan == cmd.plan)
        if op not in CONNECTOR:
            return replay(job, runtime)
        check(runtime and runtime.status == "active")
        if job.state == "done":
            return connector(settings, tenant_id, "GET")
    else:
        check(
            not db.scalar(
                select(Job.id).where(
                    Job.tenant_id == tenant_id, Job.operation == "purge"
                )
            )
        )
        pending = db.scalars(
            select(Job).where(Job.tenant_id == tenant_id, Job.state == "pending")
        ).all()
        if op in {"suspend", "stop"}:
            for prior in pending:
                finish(prior, "superseded")
        elif pending:
            check(op not in {"activate", "purge", "start", "provision"})
        if op in CONNECTOR:
            check(settings.baileys_service_url, 503)
            check(runtime and runtime.status == "active")
        job = Job(
            tenant_id=tenant_id,
            operation=op,
            key_digest=key_digest,
            request_digest=fingerprint,
            state="pending",
        )
        db.add(job)
        db.flush()
        if op not in CONNECTOR:
            # Existing services commit internally. Keep those commits inside savepoints.
            with Session(
                bind=db.connection(), join_transaction_mode="create_savepoint"
            ) as nested:
                result = apply_local(
                    nested, tenant_id, cmd, runtime_for(nested, tenant_id)
                )
            if op != "suspend" or not settings.baileys_service_url:
                finish(job)
            db.commit()
            return result
        # Persist remote intent before contacting Baileys.
        job_id = job.id
        db.commit()
        _lock_runtime_transition(db, tenant_id)
        job = db.get(Job, job_id, populate_existing=True, with_for_update=True)
        check(job.state != "superseded")
        if job.state == "done":
            return connector(settings, tenant_id, "GET")
    data = reconcile_connector(db, job, settings)
    db.commit()
    check(data is not None, 503)
    return data
