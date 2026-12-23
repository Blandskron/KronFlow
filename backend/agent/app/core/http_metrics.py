"""Trace ids, one log line and counters for every HTTP request.

Agent carries an identical copy. Labels are the route template, never the URL: paths and
queries can hold a phone number. Counters live in the process and restart with it.
"""

from collections import defaultdict
import logging
from threading import Lock
from time import perf_counter
import uuid

from starlette.datastructures import Headers

from app.core.json_logs import route_template, safe_trace_id, trace_scope

logger = logging.getLogger("app.request")
BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
# Polled every few seconds by Compose or a collector: logged only when they fail.
QUIET_ROUTES = {"/health", "/healthz", "/ready", "/readyz", "/internal/metrics"}


def metric_line(name: str, labels: dict[str, object], value: float) -> str:
    def escape(text: object) -> str:
        return str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    rendered = ",".join(f'{key}="{escape(item)}"' for key, item in labels.items())
    number = int(value) if value == int(value) else round(value, 6)
    return f"{name}{{{rendered}}} {number}" if rendered else f"{name} {number}"


class HttpMetrics:
    def __init__(self):
        self._lock = Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._durations: dict[tuple[str, str], list[float]] = {}

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        with self._lock:
            self._requests[(method, route, status)] += 1
            # One counter per bucket, then the total time and the number of requests.
            row = self._durations.setdefault((method, route), [0.0] * (len(BUCKETS) + 2))
            for index, limit in enumerate(BUCKETS):
                if seconds <= limit:
                    row[index] += 1
            row[-2] += seconds
            row[-1] += 1

    def render(self) -> list[str]:
        with self._lock:
            requests = sorted(self._requests.items())
            durations = sorted((key, list(row)) for key, row in self._durations.items())
        lines = ["# TYPE kronflow_http_requests_total counter"]
        for (method, route, status), count in requests:
            lines.append(metric_line("kronflow_http_requests_total", {"method": method, "route": route, "status": status}, count))
        name = "kronflow_http_request_duration_seconds"
        lines.append(f"# TYPE {name} histogram")
        for (method, route), row in durations:
            labels = {"method": method, "route": route}
            for limit, count in zip(BUCKETS, row):
                lines.append(metric_line(f"{name}_bucket", {**labels, "le": f"{limit:g}"}, count))
            lines.append(metric_line(f"{name}_bucket", {**labels, "le": "+Inf"}, row[-1]))
            lines.append(metric_line(f"{name}_sum", labels, row[-2]))
            lines.append(metric_line(f"{name}_count", labels, row[-1]))
        return lines


http_metrics = HttpMetrics()


def _tenant_id(scope) -> str | None:
    tenant = scope["state"].get("tenant")
    value = getattr(tenant, "auth_tenant_id", None) or getattr(tenant, "tenant_id", None)
    value = value or scope.get("path_params", {}).get("tenant_id")
    return str(value) if value is not None and str(value).isdigit() else None


class RequestTelemetryMiddleware:
    """Outermost middleware, so requests rejected by the others are counted too."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        state = scope.setdefault("state", {})
        state["request_id"] = safe_trace_id(headers.get("X-Request-ID")) or str(uuid.uuid4())
        state["correlation_id"] = safe_trace_id(headers.get("X-Correlation-ID")) or state["request_id"]
        status = 500

        async def observed_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        started = perf_counter()
        with trace_scope(request_id=state["request_id"], correlation_id=state["correlation_id"]):
            try:
                await self.app(scope, receive, observed_send)
            finally:
                seconds = perf_counter() - started
                method = scope["method"] if scope["method"] in METHODS else "OTHER"
                route = route_template(scope)
                http_metrics.observe(method, route, status, seconds)
                if status >= 400 or (route not in QUIET_ROUTES and method != "OPTIONS"):
                    logger.log(
                        logging.ERROR if status >= 500 else logging.INFO,
                        "request_completed",
                        extra={
                            "method": method, "route": route, "status": status,
                            "duration_ms": round(seconds * 1000, 1), "tenant_id": _tenant_id(scope),
                            # The service that called, set once its credential is recognised.
                            "caller": state.get("caller"),
                        },
                    )
