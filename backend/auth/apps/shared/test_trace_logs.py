"""Auth writes the shared JSON lines and forwards its trace ids (A-02)."""

import io
import json
import logging
from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.shared.logging import JsonFormatter, RequestContextFilter
from apps.shared.logging_filters import PiiRedactingLogFilter
from apps.shared.middleware import CorrelationIdMiddleware
from apps.tenants import lifecycle


class TraceLogTests(SimpleTestCase):
    def run_request(self, view, **headers):
        buffer = io.StringIO()
        handler = logging.StreamHandler(buffer)
        handler.setFormatter(JsonFormatter())
        handler.addFilter(RequestContextFilter())
        handler.addFilter(PiiRedactingLogFilter())
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            response = CorrelationIdMiddleware(view)(RequestFactory().get("/verify/secret-token", headers=headers))
        finally:
            root.removeHandler(handler)
        return response, [json.loads(line) for line in buffer.getvalue().splitlines()]

    def test_request_line_has_ids_and_no_url(self):
        def view(_request):
            logging.getLogger("probe").warning("phone=56912345678 mail=ana@example.test")
            return HttpResponse(status=204)

        _, lines = self.run_request(view, **{"X-Request-ID": "56912345678", "X-Correlation-ID": "op-1"})
        completed = lines[-1]
        self.assertEqual((completed["message"], completed["status"], completed["route"]), ("request_completed", 204, "unmatched"))
        self.assertEqual({line["correlation_id"] for line in lines}, {"op-1"})
        text = json.dumps(lines)
        for private in ("56912345678", "ana@example.test", "secret-token"):
            self.assertNotIn(private, text)

    @override_settings(OPERATIONAL_SERVICE_URL="http://operational.test", OPERATIONAL_INTERNAL_TOKEN="synthetic")
    def test_calls_to_operational_carry_the_ids(self):
        with patch.object(lifecycle.requests, "get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = {"status": "disconnected"}

            def view(_request):
                try:
                    lifecycle.command(7, "session")
                except lifecycle.requests.RequestException:
                    pass
                return HttpResponse()

            self.run_request(view, **{"X-Request-ID": "r-1", "X-Correlation-ID": "op-1"})
        headers = get.call_args.kwargs["headers"]
        self.assertEqual((headers["X-Request-ID"], headers["X-Correlation-ID"]), ("r-1", "op-1"))
        self.assertEqual(headers["X-Internal-Token"], "synthetic")
