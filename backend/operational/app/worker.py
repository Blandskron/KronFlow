"""Dedicated CLI worker process for durable ActionOutbox dispatch and scheduled campaigns."""

import argparse
import logging
import signal
import threading
import time
from datetime import datetime, timezone

from app.services.landing_messages import deliver_contact
from app.core.config import get_settings
from app.core.database import SessionLocal, create_public_tables
from app.core.json_logs import configure_json_logs
from app.core.pii_log_filter import sanitize_log_line
from app.services.tenant_lifecycle import retry_connectors
from app.services.outbox_dispatcher import StdlibOutboxTransport, run_worker_cycle
from app.services.email_event_service import forget_old_emails
from app.services.platform_admin import forget_old_records
from app.services.privacy_case_service import run_due_retention_sweeps
from app.services.worker_heartbeat import Heartbeat


logger = logging.getLogger("operational-worker")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KronFlow Operational ActionOutbox worker")
    parser.add_argument("--once", action="store_true", help="Run a single polling cycle across active tenants and exit")
    args = parser.parse_args(argv)
    configure_json_logs("operational-worker", sanitize_log_line)

    settings = get_settings()
    create_public_tables()
    transport = StdlibOutboxTransport(settings)
    heartbeat = Heartbeat(SessionLocal)

    stop_event = threading.Event()

    def _request_stop(signum, _frame):
        logger.info("Received signal %s; stopping operational-worker cleanly", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _request_stop)

    logger.info("operational-worker started (once=%s, poll=%.2fs)", args.once, settings.worker_poll_interval_seconds)
    last_retention_monotonic = 0.0
    retention_interval = 3600.0
    while not stop_event.is_set():
        heartbeat.beat()
        try:
            deliver_contact(SessionLocal, settings, transport)
        except Exception:
            logger.error("Landing notification dispatch failed")
        retry_connectors(SessionLocal, settings, heartbeat.beat)
        summary = run_worker_cycle(SessionLocal, settings=settings, transport=transport, on_progress=heartbeat.beat)
        if summary["claimed"] or summary["promoted_campaigns"] or summary["tenants_failed"]:
            logger.info("worker_cycle %s", summary)
        now_mono = time.monotonic()
        if args.once or (now_mono - last_retention_monotonic) >= retention_interval:
            ret_summary = run_due_retention_sweeps(SessionLocal, on_progress=heartbeat.beat)
            last_retention_monotonic = now_mono
            try:
                with SessionLocal() as db:
                    forget_old_emails(db, datetime.now(timezone.utc))
            except Exception:
                logger.error("Email identifier cleanup failed")
            try:
                with SessionLocal.begin() as db:
                    forgotten = forget_old_records(db, settings)
                if any(forgotten.values()):
                    logger.info("product_retention %s", forgotten)
            except Exception:
                logger.error("Product retention failed")
            if ret_summary["swept"] or ret_summary["failed"]:
                logger.info("retention_sweep %s", ret_summary)
        heartbeat.cycle_finished()
        if args.once:
            break
        stop_event.wait(max(0.1, settings.worker_poll_interval_seconds))

    logger.info("operational-worker exited")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
