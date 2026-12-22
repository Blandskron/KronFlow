from datetime import datetime, timezone
import json
import logging

from apps.shared.logging_filters import sanitize_log_text


class RequestContextFilter(logging.Filter):
    """Attach request/correlation identifiers of the in-flight request to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        from apps.shared.middleware import current_request

        request = current_request()
        record.request_id = getattr(request, "request_id", "") if request is not None else ""
        record.correlation_id = getattr(request, "correlation_id", "") if request is not None else ""
        return True


# Same closed list as `json_logs.py` in the FastAPI services.
FIELDS = ("request_id", "correlation_id", "tenant_id", "method", "route", "status", "duration_ms")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": "auth",
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in FIELDS:
            value = getattr(record, field, None)
            if value is not None and value != "":
                payload[field] = value
        if record.exc_info:
            payload["exception"] = sanitize_log_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)
