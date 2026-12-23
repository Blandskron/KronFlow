"""JSON logs, forwarded trace ids and internal metrics (A-02)."""

import io
import json
import logging

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import get_settings
from app.core.json_logs import JsonFormatter
from app.core.logging import sanitize_log_text
from app.infrastructure.operational_context import operational_context_client
from app.main import app

INTERNAL = "synthetic-internal"
PHONE = "56912345678"


@pytest.fixture
def internal(monkeypatch):
    monkeypatch.setenv("INTERNAL_TOKEN", "synthetic-to-operational")
    monkeypatch.setenv("OPERATOR_TOKEN", INTERNAL)
    monkeypatch.setenv("BAILEYS_INTERNAL_TOKEN", "synthetic-bridge")
    monkeypatch.setenv("PERSISTENCE_MODE", "operational")
    monkeypatch.setenv("OPERATIONAL_SERVICE_URL", "http://operational.test")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def lines():
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter("agent", sanitize_log_text))
    root = logging.getLogger()
    root.addHandler(handler)
    yield lambda: [json.loads(line) for line in buffer.getvalue().splitlines()]
    root.removeHandler(handler)


def test_a_whatsapp_turn_keeps_its_id_on_the_way_to_operational(internal, lines, monkeypatch):
    seen = []

    def answer(request):
        seen.append(request.headers)
        return httpx.Response(503, json={})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(operational_context_client, "_client", lambda: client)
    correlation = "7f0d3c56-2f5e-4c3e-9c56-0b8f8c6f1a11"
    response = TestClient(app).post(
        "/api/v1/agent/internal/whatsapp/7",
        json={"tenant_id": "7", "channel": "whatsapp", "conversation_id": PHONE,
              "customer": {"external_id": PHONE, "phone": PHONE}, "message": {"content": "Hola, soy Ana"}},
        headers={"X-Baileys-Token": "synthetic-bridge", "X-Request-ID": "hop-1", "X-Correlation-ID": correlation},
    )
    assert response.headers["X-Correlation-ID"] == correlation
    assert seen and {headers["X-Correlation-ID"] for headers in seen} == {correlation}
    completed = [line for line in lines() if line["message"] == "request_completed"]
    assert [(line["route"], line["tenant_id"], line["request_id"], line["correlation_id"]) for line in completed] == [
        ("/api/v1/agent/internal/whatsapp/{tenant_id}", "7", "hop-1", correlation)]
    text = json.dumps(lines())
    assert PHONE not in text and "Ana" not in text


def test_metrics_are_internal_and_can_be_disabled(internal, monkeypatch):
    client = TestClient(app)
    client.get("/healthz")
    client.get(f"/api/v1/agent/conversations/{PHONE}")
    assert client.get("/internal/metrics").status_code == 401
    text = client.get("/internal/metrics", headers={"X-Internal-Token": INTERNAL}).text
    assert 'kronflow_http_requests_total{method="GET",route="/healthz",status="200"}' in text
    assert "/api/v1/agent/conversations/{conversation_id}" in text and PHONE not in text
    monkeypatch.setenv("METRICS_ENABLED", "false")
    get_settings.cache_clear()
    assert client.get("/internal/metrics", headers={"X-Internal-Token": INTERNAL}).status_code == 404
