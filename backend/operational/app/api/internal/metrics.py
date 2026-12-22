from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.http_metrics import http_metrics
from app.core.security import require_internal_token
from app.services.metrics_service import render_background_metrics

router = APIRouter(prefix="/internal/metrics", tags=["Internal Metrics"], dependencies=[Depends(require_internal_token)])


@router.get("", response_class=PlainTextResponse)
def read_metrics(db: Session = Depends(get_db)):
    """Prometheus text format. HTTP counters belong to this process; queues and worker, to the database."""
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Metrics are disabled")
    return "\n".join([*http_metrics.render(), *render_background_metrics(db)]) + "\n"
