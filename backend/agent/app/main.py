from contextlib import asynccontextmanager
import hmac

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.routes.agent import router as agent_router
from app.api.v1.routes.context import router as context_router
from app.api.v1.routes.rules import router as rules_router
from app.api.v1.routes.setup import router as setup_router
from app.api.v1.routes.traces import router as traces_router
from app.core.config import get_settings
from app.core.contracts import (
    api_contract_middleware,
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.core.database import check_database, create_tables
from app.core.http_metrics import RequestTelemetryMiddleware, http_metrics
from app.core.logging import configure_logging
from app.core.request_limits import ContextBodyLimitMiddleware
from app.infrastructure.operational_context import operational_context_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.allow_local_db_bootstrap:
        create_tables()
    yield
    operational_context_client.close()


settings = get_settings()
configure_logging()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(ContextBodyLimitMiddleware)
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

app.add_middleware(RequestTelemetryMiddleware)

app.include_router(context_router)
app.include_router(setup_router)
app.include_router(agent_router)
app.include_router(rules_router)
app.include_router(traces_router)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok", "service": "kronflow-agent"}


@app.get("/healthz", tags=["Health"])
def healthz():
    return health()


@app.get("/ready", tags=["Health"])
def ready():
    if settings.persistence_mode == "operational":
        if not operational_context_client.ping():
            raise HTTPException(status_code=503, detail="Operational unavailable")
        return {"status": "ready", "persistence": "delegated"}
    try:
        if check_database():
            return {"status": "ready"}
    except SQLAlchemyError:
        pass
    raise HTTPException(status_code=503, detail="Database unavailable")


@app.get("/internal/metrics", include_in_schema=False)
def metrics(token: str = Header(default="", alias="X-Internal-Token")):
    expected = get_settings().internal_token
    if not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid internal credentials")
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Metrics are disabled")
    return PlainTextResponse("\n".join(http_metrics.render()) + "\n")
