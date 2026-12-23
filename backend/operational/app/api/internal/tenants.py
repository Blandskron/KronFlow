import secrets

from fastapi import APIRouter, Header, Response, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services import tenant_lifecycle as lifecycle
from app.core.database import get_db
from app.core.security import internal_caller
from app.core.tenant_resolver import TenantContext, ensure_runtime_is_usable
from app.public_models.tenant_runtime import TenantRuntime
from app.schemas.tenant import RotateIngestKeyResponse, TenantProvisionRequest, TenantProvisionResponse, TenantRuntimeResponse
from app.services.demo_seed_service import seed_demo_tenant_data
from app.services.tenant_provisioning_service import provision_tenant, purge_tenant_schema, rotate_ingest_key, set_tenant_status

router = APIRouter(prefix="/internal/tenants", tags=["Internal Tenants"], dependencies=[Depends(internal_caller("auth"))])
shared_router = APIRouter(prefix="/internal/tenants", tags=["Internal Tenants"], dependencies=[Depends(internal_caller("auth", "agent"))])


def legacy_writer(settings=Depends(get_settings)):
    lifecycle.check(not settings.tenant_lifecycle_enabled, 409)


@router.post("/{tenant_id}/lifecycle")
def submit_command(tenant_id: int, command: lifecycle.Command, response: Response,
                   x_purge_authorization: str = Header(default=""),
                   idempotency_key: str = Header(min_length=1, max_length=200),
                   db: Session = Depends(get_db), settings=Depends(get_settings)):
    response.headers["Cache-Control"] = "no-store"
    if command.operation == "purge":
        expected = settings.tenant_lifecycle_purge_token
        lifecycle.check(expected and secrets.compare_digest(expected.encode(), x_purge_authorization.encode()), 403)
    return lifecycle.submit(db, settings, tenant_id, idempotency_key, command)


@router.get("/{tenant_id}/lifecycle/session")
def read_session(tenant_id: int, response: Response, db: Session = Depends(get_db), settings=Depends(get_settings)):
    lifecycle.enabled(settings)
    runtime = lifecycle.runtime_for(db, tenant_id)
    lifecycle.check(runtime and runtime.status == "active")
    response.headers["Cache-Control"] = "no-store"
    return lifecycle.connector(settings, tenant_id, "GET")


@router.post("/provision", response_model=TenantProvisionResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(legacy_writer)])
def provision(request: TenantProvisionRequest, db: Session = Depends(get_db)):
    runtime, ingest_key, created = provision_tenant(db, request)
    return TenantProvisionResponse(runtime=runtime, ingest_key=ingest_key, created=created)


@shared_router.get("/{tenant_id}/runtime", response_model=TenantRuntimeResponse)
def get_runtime(tenant_id: int, db: Session = Depends(get_db)):
    runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant_id))
    if not runtime:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    return runtime


@router.post("/{tenant_id}/suspend", response_model=TenantRuntimeResponse, dependencies=[Depends(legacy_writer)])
def suspend(tenant_id: int, db: Session = Depends(get_db)):
    runtime = set_tenant_status(db, tenant_id, "suspended")
    if not runtime:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    return runtime


@router.post("/{tenant_id}/activate", response_model=TenantRuntimeResponse, dependencies=[Depends(legacy_writer)])
def activate(tenant_id: int, db: Session = Depends(get_db)):
    runtime = set_tenant_status(db, tenant_id, "active")
    if not runtime:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    return runtime


@router.post("/{tenant_id}/rotate-ingest-key", response_model=RotateIngestKeyResponse, dependencies=[Depends(legacy_writer)])
def rotate_key(tenant_id: int, db: Session = Depends(get_db)):
    runtime, ingest_key = rotate_ingest_key(db, tenant_id)
    if not runtime or not ingest_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    return RotateIngestKeyResponse(tenant_code=runtime.tenant_code, ingest_key=ingest_key)


@router.post("/{tenant_id}/demo-seed", dependencies=[Depends(legacy_writer)])
def seed_demo_data(tenant_id: int, db: Session = Depends(get_db)):
    runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant_id))
    if not runtime:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    ensure_runtime_is_usable(runtime)
    tenant = TenantContext(
        auth_tenant_id=runtime.auth_tenant_id,
        tenant_slug=runtime.tenant_slug,
        schema_name=runtime.schema_name,
        tenant_code=runtime.tenant_code,
        plan=runtime.plan,
        status=runtime.status,
    )
    return seed_demo_tenant_data(db, tenant)


@router.delete("/{tenant_id}/purge", dependencies=[Depends(legacy_writer)])
def purge_tenant(tenant_id: int, db: Session = Depends(get_db)):
    """Physically drop a tenant PostgreSQL schema after grace window (PRV-018)."""
    result = purge_tenant_schema(db, tenant_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant runtime not found")
    return result
