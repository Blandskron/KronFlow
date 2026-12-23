"""One JSON log line format and one trace context for every Python service.

Operational, Agent, Mail and BFF carry an identical copy of this file (`test_trace_and_signals.py` in
Operational compares them), so a line means the same whichever service wrote it. The field
list is closed: nothing else attached to a record reaches the output, and every text goes
through the service's own redaction first.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
import traceback

SAFE_TRACE_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
# Digits alone may be a phone number; ids are generated as UUIDs, so nothing is lost.
PHONE_LIKE_ID = re.compile(r"\d{7,15}")
FIELDS = ("request_id", "correlation_id", "tenant_id", "caller", "method", "route", "status", "duration_ms")
QUIET_LOGGERS = ("httpx", "httpcore")

request_id_var: ContextVar[str | None] = ContextVar("trace_request_id", default=None)
correlation_id_var: ContextVar[str | None] = ContextVar("trace_correlation_id", default=None)
tenant_id_var: ContextVar[str | None] = ContextVar("trace_tenant_id", default=None)
_CONTEXT = {"request_id": request_id_var, "correlation_id": correlation_id_var, "tenant_id": tenant_id_var}


def safe_trace_id(value: str | None) -> str | None:
    """Accept a caller's id only when it cannot forge log fields nor be a phone number."""
    if not value or not SAFE_TRACE_ID.fullmatch(value) or PHONE_LIKE_ID.fullmatch(value):
        return None
    return value


@contextmanager
def trace_scope(*, request_id: str | None, correlation_id: str | None, tenant_id: object = None) -> Iterator[None]:
    values = (request_id, correlation_id, None if tenant_id is None else str(tenant_id))
    tokens = [(variable, variable.set(value)) for variable, value in zip(_CONTEXT.values(), values)]
    try:
        yield
    finally:
        for variable, token in reversed(tokens):
            variable.reset(token)


def trace_headers() -> dict[str, str]:
    """Headers for another KronFlow service. Never send them to a third party."""
    pairs = (("X-Request-ID", request_id_var.get()), ("X-Correlation-ID", correlation_id_var.get()))
    return {name: value for name, value in pairs if value}


def route_template(scope) -> str:
    """Path pattern of the matched route, never the URL: it can hold a phone number or a token."""
    # FastAPI keeps the prefixes of nested routers here; `route` only knows its own.
    context = scope.get("fastapi", {}).get("effective_route_context")
    return getattr(context, "path", None) or getattr(scope.get("route"), "path", None) or "unmatched"


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str, sanitize: Callable[[str], str]):
        super().__init__()
        self.service = service
        self.sanitize = sanitize

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": self.sanitize(record.getMessage()),
        }
        for field in FIELDS:
            value = getattr(record, field, None)
            if value is None and field in _CONTEXT:
                value = _CONTEXT[field].get()
            if value is not None and value != "":
                payload[field] = value if isinstance(value, (int, float)) else self.sanitize(str(value))
        if record.exc_info and record.exc_info[0] is not None:
            # Class and frames only: database errors carry the row's values in their text.
            frames = "".join(traceback.format_tb(record.exc_info[2]))
            payload["exception"] = f"{frames}{record.exc_info[0].__name__}"
        return json.dumps(payload, ensure_ascii=False)


def configure_json_logs(service: str, sanitize: Callable[[str], str]) -> None:
    """Send every record to stdout as JSON, including the ones uvicorn writes."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(handler.formatter, JsonFormatter) for handler in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter(service, sanitize))
        root.addHandler(handler)
    for name in ("uvicorn", "uvicorn.error"):
        server = logging.getLogger(name)
        server.handlers.clear()
        server.propagate = True
    # The access log repeats `request_completed` with the raw URL, which can hold a phone number.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    # HTTP clients log full URLs at INFO.
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
