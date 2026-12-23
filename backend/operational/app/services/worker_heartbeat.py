"""Worker heartbeat: a local file for the container healthcheck and a row for the metrics."""

import logging
from pathlib import Path
import tempfile
import time

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.public_models.worker_heartbeat import WorkerHeartbeat

logger = logging.getLogger("operational-worker")
WORKER_NAME = "operational-worker"
# Same path in the Compose healthcheck of the worker.
HEARTBEAT_FILE = Path(tempfile.gettempdir()) / "kronflow-worker.heartbeat"
WRITE_EVERY_SECONDS = 5.0
# The longest silent step is one HTTP call (15 s); a stop still shows in under a minute.
STALE_AFTER_SECONDS = 45


class Heartbeat:
    """`beat` runs before every job, so a long cycle is not mistaken for a stopped worker."""

    def __init__(self, session_factory, path: Path = HEARTBEAT_FILE):
        self._factory = session_factory
        self._path = path
        self._written = float("-inf")
        self._cycle_finished = False

    def cycle_finished(self) -> None:
        self._cycle_finished = True
        self.beat()

    def beat(self) -> None:
        """Never raises: a heartbeat that cannot be written must not stop the work."""
        try:
            self._path.touch()
        except OSError:
            logger.warning("worker_heartbeat outcome=file_unavailable")
        if time.monotonic() - self._written < WRITE_EVERY_SECONDS:
            return
        self._written = time.monotonic()
        # Database clock on both sides: the reader compares with the same one.
        values = {"beat_at": func.now()}
        if self._cycle_finished:
            values["cycle_at"] = func.now()
        try:
            with self._factory() as db, db.begin():
                db.execute(
                    insert(WorkerHeartbeat)
                    .values(name=WORKER_NAME, **values)
                    .on_conflict_do_update(index_elements=["name"], set_=values)
                )
            self._cycle_finished = False
        except SQLAlchemyError:
            logger.warning("worker_heartbeat outcome=database_unavailable")
