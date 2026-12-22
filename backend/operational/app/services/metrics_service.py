"""Queue and worker signals for `/internal/metrics`.

Labels come from closed lists. No tenant, person or conversation is identified: the logs
carry the tenant id when a queue has to be traced to one.
"""

from collections import defaultdict
import logging

from sqlalchemy import case, func, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.http_metrics import metric_line
from app.public_models.lifecycle_job import LifecycleJob
from app.public_models.tenant_runtime import TenantRuntime
from app.public_models.worker_heartbeat import WorkerHeartbeat
from app.services.outbox_dispatcher import SUPPORTED_ACTION_TYPES
from app.services.tenant_data import bind_tenant_session
from app.services.worker_heartbeat import STALE_AFTER_SECONDS, WORKER_NAME
from app.tenant_models.action_outbox import ActionOutboxJob
from app.tenant_models.whatsapp_turn import WhatsAppTurn, WhatsAppTurnJob

logger = logging.getLogger(__name__)
# Finished states are left out: they only grow and need a full scan.
OPEN_OUTBOX_STATES = ("pending", "claimed", "executing", "unknown", "failed")
OPEN_TURN_STATES = ("received", "generating", "prepared", "sending", "unknown")


def _age(column):
    return func.extract("epoch", func.now() - func.min(column))


def _outbox_rows(db: Session):
    kind = case((ActionOutboxJob.action_type.in_(SUPPORTED_ACTION_TYPES), ActionOutboxJob.action_type), else_="other")
    # Work scheduled for later is not late.
    due = case(
        ((ActionOutboxJob.state == "pending") & (ActionOutboxJob.available_at <= func.now()), ActionOutboxJob.available_at)
    )
    return db.execute(
        select(kind, ActionOutboxJob.state, func.count(), _age(due))
        .where(ActionOutboxJob.state.in_(OPEN_OUTBOX_STATES))
        .group_by(kind, ActionOutboxJob.state)
    ).all()


def _turn_rows(db: Session):
    exhausted = WhatsAppTurn.last_error.is_not_distinct_from("attempt_limit_reached")
    state = case((exhausted, "failed"), else_=WhatsAppTurn.state)
    waiting = case((~exhausted & WhatsAppTurn.state.in_(("received", "prepared")), WhatsAppTurn.created_at))
    rows = db.execute(
        select(state, func.count(), _age(waiting))
        .select_from(WhatsAppTurn)
        .join(WhatsAppTurnJob, WhatsAppTurnJob.turn_id == WhatsAppTurn.id)
        .where(WhatsAppTurn.state.in_(OPEN_TURN_STATES))
        .group_by(state)
    ).all()
    return [("whatsapp.turn", *row) for row in rows]


def _lifecycle_rows(db: Session):
    due = case(((LifecycleJob.state == "pending") & (LifecycleJob.available_at <= func.now()), LifecycleJob.available_at))
    rows = db.execute(
        select(LifecycleJob.state, func.count(), _age(due))
        .where(LifecycleJob.state.not_in(("done", "superseded")))
        .group_by(LifecycleJob.state)
    ).all()
    return [("tenant.lifecycle", *row) for row in rows]


def _queue_metrics(db: Session) -> list[str]:
    counts: dict[tuple[str, str], int] = defaultdict(int)
    oldest: dict[str, float] = {}
    failed = 0

    def add(rows):
        for kind, state, count, age in rows:
            counts[(kind, state)] += count
            if age is not None:
                oldest[kind] = max(oldest.get(kind, 0.0), float(age))

    add(_lifecycle_rows(db))
    schemas = list(db.scalars(select(TenantRuntime.schema_name).where(TenantRuntime.status == "active")))
    db.rollback()
    for schema in schemas:
        try:
            bind_tenant_session(db, schema)
            present = set(inspect(db.connection()).get_table_names(schema=schema))
            rows = []
            if ActionOutboxJob.__tablename__ in present:
                rows += _outbox_rows(db)
            if WhatsAppTurnJob.__tablename__ in present:
                rows += _turn_rows(db)
            add(rows)
        except SQLAlchemyError as exc:
            failed += 1
            logger.warning("metrics_queue_read outcome=failed err_type=%s", type(exc).__name__)
        finally:
            db.rollback()

    lines = ["# TYPE kronflow_jobs gauge"]
    lines += [metric_line("kronflow_jobs", {"kind": kind, "state": state}, count) for (kind, state), count in sorted(counts.items())]
    lines.append("# TYPE kronflow_jobs_oldest_due_seconds gauge")
    lines += [metric_line("kronflow_jobs_oldest_due_seconds", {"kind": kind}, round(age, 1)) for kind, age in sorted(oldest.items())]
    lines += ["# TYPE kronflow_queue_read_failures gauge", metric_line("kronflow_queue_read_failures", {}, failed)]
    return lines


def _worker_metrics(db: Session) -> list[str]:
    row = db.execute(
        select(
            func.extract("epoch", func.now() - WorkerHeartbeat.beat_at),
            func.extract("epoch", func.now() - WorkerHeartbeat.cycle_at),
        ).where(WorkerHeartbeat.name == WORKER_NAME)
    ).first()
    beat, cycle = (row[0], row[1]) if row else (None, None)
    labels = {"worker": WORKER_NAME}
    up = beat is not None and beat <= STALE_AFTER_SECONDS
    lines = ["# TYPE kronflow_worker_up gauge", metric_line("kronflow_worker_up", labels, int(up))]
    for name, age in (("kronflow_worker_heartbeat_age_seconds", beat), ("kronflow_worker_last_cycle_age_seconds", cycle)):
        if age is not None:
            lines += [f"# TYPE {name} gauge", metric_line(name, labels, round(float(age), 1))]
    return lines


def render_background_metrics(db: Session) -> list[str]:
    return [*_worker_metrics(db), *_queue_metrics(db)]
