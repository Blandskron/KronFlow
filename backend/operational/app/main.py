from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.ingest.whatsapp import router as whatsapp_ingest_router
from app.api.internal.context import router as internal_context_router, shared_router as shared_context_router
from app.api.internal.email_events import router as internal_email_events_router
from app.api.internal.identity import answer as identity_answer, router as internal_identity_router
from app.api.internal.metrics import router as internal_metrics_router
from app.api.internal.migrations import router as internal_migrations_router
from app.api.internal.product_privacy import router as privacy_router
from app.api.internal.landing import router as landing_router
from app.api.internal.tenants import router as internal_tenants_router, shared_router as shared_tenants_router
from app.api.v1.agents import router as agents_router
from app.api.v1.ai_extensions import router as ai_extensions_router
from app.api.v1.ai_proposals import router as ai_proposals_router
from app.api.v1.analytics import router as analytics_router
from app.api.v1.campaigns import router as campaigns_router
from app.api.v1.capture import router as capture_router
from app.api.v1.commerce import router as commerce_router
from app.api.v1.company import router as company_router
from app.api.v1.connectors import router as connectors_router
from app.api.v1.contact import public_router as public_product_router, router as contact_router
from app.api.v1.contacts import router as contacts_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.domain_events import router as domain_events_router
from app.api.v1.integrations import router as integrations_router
from app.api.v1.leads import router as leads_router
from app.api.v1.mcp import router as mcp_router
from app.api.v1.me import media_router, router as me_router
from app.api.v1.mcp_clients import router as mcp_clients_router
from app.api.v1.opportunities import router as opportunities_router
from app.api.v1.operational import router as operational_router
from app.api.v1.post_v1 import router as post_v1_router
from app.api.v1.tools import router as tools_router
from app.api.v1.voice import router as voice_router
from app.api.v1.webchat import router as webchat_router
from app.api.v1.workflows import router as workflows_router
from app.core import external_identity
from app.core.config import get_settings
from app.core.admission import IngestAdmissionMiddleware, PublicBodyLimitMiddleware
from app.core.contracts import (
    api_contract_middleware,
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.core.database import check_database, create_public_tables
from app.core.http_metrics import RequestTelemetryMiddleware
from app.core.json_logs import configure_json_logs
from app.core.logging_filters import install_redaction
from app.core.pii_log_filter import sanitize_log_line
from app.core.webchat_cors import PublicWebchatCorsMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_public_tables()
    yield


install_redaction()
configure_json_logs("operational", sanitize_log_line)
external_identity.authority = identity_answer
settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(IngestAdmissionMiddleware)
app.add_middleware(PublicBodyLimitMiddleware)
app.middleware("http")(api_contract_middleware)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Outside the dashboard CORS, so embedded widgets get their own credential-less CORS before the dashboard allowlist.
app.add_middleware(PublicWebchatCorsMiddleware)
app.add_middleware(RequestTelemetryMiddleware)

app.include_router(privacy_router)
app.include_router(landing_router)
app.include_router(internal_tenants_router)
app.include_router(shared_tenants_router)
app.include_router(internal_migrations_router)
app.include_router(internal_metrics_router)
app.include_router(internal_email_events_router)
app.include_router(internal_identity_router)
app.include_router(internal_context_router)
app.include_router(shared_context_router)
app.include_router(whatsapp_ingest_router)
app.include_router(leads_router)
app.include_router(opportunities_router)
app.include_router(contacts_router)
app.include_router(conversations_router)
app.include_router(analytics_router)
app.include_router(campaigns_router)
app.include_router(capture_router)
app.include_router(domain_events_router)
app.include_router(agents_router)
app.include_router(ai_extensions_router)
app.include_router(ai_proposals_router)
app.include_router(post_v1_router)
app.include_router(integrations_router)
app.include_router(mcp_router)
app.include_router(mcp_clients_router)
app.include_router(commerce_router)
app.include_router(company_router)
app.include_router(me_router)
app.include_router(media_router)
app.include_router(contact_router)
app.include_router(public_product_router)
app.include_router(connectors_router)
app.include_router(voice_router)
app.include_router(tools_router)
app.include_router(webchat_router)
app.include_router(workflows_router)
app.include_router(operational_router)


@app.get("/healthz", tags=["Health"])
def healthz():
    return {"status": "ok"}


@app.get("/health", tags=["Health"])
def health():
    return healthz()


@app.get("/readyz", tags=["Health"])
def readyz():
    try:
        if check_database():
            return {"status": "ready"}
    except (SQLAlchemyError, OSError):
        pass
    raise HTTPException(status_code=503, detail="Database unavailable")
