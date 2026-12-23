"""Regression tests for the agent audit (AGT-* in backend/agent/AUDIT.md)."""

import json

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.v1.routes import agent as agent_route
from app.api.v1.routes import context as context_route
from app.application.orchestration import agent_runtime
from app.core import contracts
from app.core import tenant as tenant_module
from app.core.config import Settings
from app.core.contracts import api_contract_middleware, unhandled_exception_handler
from app.core.security import CurrentPrincipal, get_current_principal
from app.infrastructure import operational_context as operational_module
from app.infrastructure.llm.groq import GroqClient
from app.infrastructure.operational_context import (
    OperationalContextClient,
    OperationalContextSource,
    operational_context_client,
)
from app.main import app


INTERNAL = "synthetic-internal"


def _settings(**overrides):
    values = dict(
        _env_file=None,
        persistence_mode="operational",
        internal_token="synthetic-to-operational",
        operational_caller_token=INTERNAL,
        baileys_internal_token="synthetic-channel",
        operational_service_url="http://operational.test",
        chat_provider="local",
    )
    values.update(overrides)
    return Settings(**values)


def _turn(content="Cuál es el horario?", **extra):
    return {
        "channel": "webchat",
        "conversation_id": "41",
        "customer": {"external_id": "visitor-1"},
        "message": {"type": "text", "content": content, "attachments": []},
        "metadata": {"raw_payload": {"operational_conversation_id": 41}},
        **extra,
    }


def _manager():
    return CurrentPrincipal("10", "1", ["MANAGER"], ["agents.create", "users.read", "audit.read"], {"token_type": "access"})


@pytest.fixture
def operational_mode(monkeypatch):
    settings = _settings()
    for module in (agent_route, agent_runtime, context_route, tenant_module, operational_module):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(operational_context_client, "require_active_workspace", lambda tenant_id: None)
    return settings


def _source(content="Atendemos de lunes a viernes de 9 a 18 horas."):
    return [OperationalContextSource(document_id=3, chunk_id=9, title="Horario", score=0.9, content=content)]


# AGT-P1-01 — Operational's webchat could never reach the agent: /messages only accepts user JWTs.
def test_internal_channel_route_requires_the_internal_token(operational_mode, monkeypatch):
    monkeypatch.setattr(operational_context_client, "retrieve_sources", lambda *a, **k: _source())
    monkeypatch.setattr(agent_runtime, "_record_trace_best_effort", lambda *a, **k: None)
    client = TestClient(app)
    url = "/api/v1/agent/internal/tenants/1/messages"

    assert client.post(url, json=_turn()).status_code == 401
    assert client.post(url, json=_turn(), headers={"X-Internal-Token": "wrong"}).status_code == 401
    assert client.post(url, json=_turn(), headers={"X-Baileys-Token": "synthetic-channel"}).status_code == 401

    response = client.post(url, json=_turn(), headers={"X-Internal-Token": INTERNAL})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tenant_id"] == "1" and data["conversation_id"] == "41"
    assert "lunes a viernes" in data["reply"]["content"]

    mismatch = client.post(url, json=_turn(tenant_id="2"), headers={"X-Internal-Token": INTERNAL})
    assert mismatch.status_code == 403
    assert client.post("/api/v1/agent/internal/tenants/0/messages", json=_turn(), headers={"X-Internal-Token": INTERNAL}).status_code == 422
    # The internal token never authenticates the public routes.
    assert client.post("/api/v1/agent/messages", json=_turn(), headers={"X-Internal-Token": INTERNAL}).status_code == 401


def test_each_internal_route_accepts_only_its_caller(operational_mode, monkeypatch):
    settings = _settings(operator_token="synthetic-operator", operational_caller_token=f"synthetic-new {INTERNAL}")
    for module in ("app.main", "app.api.v1.routes.agent"):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    monkeypatch.setattr(operational_context_client, "retrieve_sources", lambda *a, **k: _source())
    monkeypatch.setattr(agent_runtime, "_record_trace_best_effort", lambda *a, **k: None)
    client = TestClient(app)
    tokens = ("synthetic-new", INTERNAL, "synthetic-channel", "synthetic-operator", "synthetic-to-operational", "")
    routes = (
        ("POST", "/api/v1/agent/internal/tenants/1/messages", "X-Internal-Token", _turn(), {"synthetic-new", INTERNAL}),
        ("POST", "/api/v1/agent/internal/whatsapp/1", "X-Baileys-Token", _turn(channel="whatsapp"), {"synthetic-channel"}),
        ("GET", "/internal/metrics", "X-Internal-Token", None, {"synthetic-operator"}),
    )
    for method, url, header, payload, accepted in routes:
        for token in tokens:
            response = client.request(method, url, json=payload, headers={header: token})
            assert response.status_code == (200 if token in accepted else 401), (url, token, response.text)


def test_internal_channel_route_rejects_inactive_workspaces(operational_mode, monkeypatch):
    def inactive(tenant_id):
        raise HTTPException(status_code=403, detail="Workspace is not active")

    monkeypatch.setattr(operational_context_client, "require_active_workspace", inactive)
    response = TestClient(app).post(
        "/api/v1/agent/internal/tenants/1/messages", json=_turn(), headers={"X-Internal-Token": INTERNAL},
    )
    assert response.status_code == 403


# AGT-P1-02 — greetings, thanks, early handoffs and "context unavailable" ignored is_simulation.
@pytest.mark.parametrize("content", ["Hola", "Gracias", "Quiero hablar con una persona"])
def test_simulation_never_creates_proposals_on_short_circuit_replies(operational_mode, monkeypatch, content):
    created = []
    monkeypatch.setattr(operational_context_client, "create_proposal", lambda tenant_id, payload: created.append(payload))
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)
    turn = _turn(content)
    turn["metadata"]["raw_payload"]["proposed_action"] = {
        "type": "crm.contact.rename", "resource_id": 5, "arguments": {"name": "Ana"},
    }

    response = TestClient(app).post("/api/v1/agent/simulate", json=turn)
    assert response.status_code == 200
    assert created == []

    live = TestClient(app).post("/api/v1/agent/messages", json=turn)
    assert live.status_code == 200
    assert len(created) == 1


def test_simulation_with_unavailable_context_has_no_side_effects(operational_mode, monkeypatch):
    created = []

    def unavailable(*args, **kwargs):
        raise HTTPException(status_code=503, detail="Operational context service is unavailable")

    monkeypatch.setattr(operational_context_client, "retrieve_sources", unavailable)
    monkeypatch.setattr(operational_context_client, "create_proposal", lambda tenant_id, payload: created.append(payload))
    monkeypatch.setattr(agent_runtime, "_record_trace_best_effort", lambda *a, **k: None)
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)

    response = TestClient(app).post("/api/v1/agent/simulate", json=_turn("Necesito saber el precio"))
    assert response.status_code == 200
    assert response.json()["data"]["requires_human"] is True
    assert created == []


# AGT-P1-03 — business rules and simulator corrections were stored but never reached the model.
def test_active_rules_for_the_agent_shape_the_prompt(operational_mode, monkeypatch):
    settings = _settings(chat_provider="groq", groq_api_key=SecretStr("synthetic-groq"))
    monkeypatch.setattr(agent_runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(operational_context_client, "retrieve_sources", lambda *a, **k: _source())
    monkeypatch.setattr(operational_context_client, "resolve_active_agent", lambda *a, **k: None)
    monkeypatch.setattr(
        operational_context_client, "get_tenant_ai_policy",
        lambda tenant_id: {"ai_enabled": True, "allow_external_ai_transfer": True, "memory_auto_capture": False},
    )
    monkeypatch.setattr(
        operational_context_client, "list_rules",
        lambda tenant_id: [
            {"id": 1, "name": "Tono", "content": "Tutea siempre al cliente.", "priority": 20, "is_active": True, "agent_id": None},
            {"id": 2, "name": "Precios", "content": "Nunca prometas descuentos.", "priority": 10, "is_active": True, "agent_id": None},
            {"id": 3, "name": "Pausada", "content": "Regla inactiva.", "priority": 1, "is_active": False, "agent_id": None},
            {"id": 4, "name": "Otro agente", "content": "Regla de otro agente.", "priority": 1, "is_active": True, "agent_id": 99},
        ],
    )
    monkeypatch.setattr(agent_runtime, "_record_trace_best_effort", lambda *a, **k: None)
    prompts = []

    def complete(self, messages):
        prompts.append(messages)
        return "Atendemos de lunes a viernes."

    monkeypatch.setattr(GroqClient, "complete", complete)
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)

    response = TestClient(app).post("/api/v1/agent/simulate", json=_turn())
    assert response.status_code == 200
    system = prompts[0][0].content
    assert system.index("Nunca prometas descuentos.") < system.index("Tutea siempre al cliente.")
    assert "Regla inactiva." not in system and "Regla de otro agente." not in system


def test_rules_lookup_failure_still_answers(operational_mode, monkeypatch):
    def broken(tenant_id):
        raise HTTPException(status_code=502, detail="Operational context request failed")

    monkeypatch.setattr(operational_context_client, "list_rules", broken)
    assert agent_runtime._safe_load_rules("1", None) == []


def test_rules_block_is_bounded():
    rules = [f"Regla {index}: " + "x" * 400 for index in range(30)]
    block = agent_runtime._rules_block(rules)
    assert len(block) <= agent_runtime.MAX_RULES_BLOCK_CHARS + 100
    assert agent_runtime._applicable_rules(
        [{"name": str(i), "content": "c", "priority": i, "is_active": True} for i in range(30)], None,
    ) == [f"{i}: c" for i in range(agent_runtime.MAX_PROMPT_RULES)]


# AGT-P1-04 — local-only conversation routes crashed with 500 in the default operational mode.
@pytest.mark.parametrize("path", ["/api/v1/agent/conversations/41", "/api/v1/agent/conversations/41/messages"])
def test_local_only_conversation_routes_answer_501_in_operational_mode(operational_mode, monkeypatch, path):
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)
    response = TestClient(app).get(path)
    assert response.status_code == 501
    assert response.json()["error_code"].startswith("AGENT_CORE_501_")


def test_unhandled_errors_use_the_standard_envelope_without_details():
    probe = FastAPI()
    probe.middleware("http")(api_contract_middleware)
    probe.add_exception_handler(Exception, unhandled_exception_handler)

    @probe.get("/boom")
    def boom():
        raise RuntimeError("secret connection string")

    response = TestClient(probe, raise_server_exceptions=False).get("/boom", headers={"X-Request-ID": "req-1"})
    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "Internal server error" and "secret" not in response.text
    assert body["meta"]["request_id"] == "req-1"
    assert response.headers["X-Request-ID"] == "req-1"


# AGT-P1-05 — Operational failures leaked as-is (an internal 401 looked like an expired session).
def _client_answering(handler):
    client = OperationalContextClient()
    client._http = httpx.Client(transport=httpx.MockTransport(handler))
    return client


@pytest.fixture
def operational_url(monkeypatch):
    monkeypatch.setattr(operational_module, "get_settings", lambda: _settings())


@pytest.mark.parametrize(
    ("downstream", "body", "expected_status", "expected_detail"),
    [
        (401, {"detail": "Invalid internal token"}, 502, "Operational context request failed"),
        (500, {"detail": "Traceback ..."}, 502, "Operational context request failed"),
        (404, {"detail": "Document not found"}, 404, "Document not found"),
        (422, {"detail": [{"loc": ["body"], "msg": "bad"}]}, 422, "Operational context request failed"),
        (409, "not json", 409, "Operational context request failed"),
    ],
)
def test_operational_errors_are_mapped_without_leaking(operational_url, downstream, body, expected_status, expected_detail):
    def handler(request):
        if isinstance(body, str):
            return httpx.Response(downstream, text=body)
        return httpx.Response(downstream, json=body)

    with pytest.raises(HTTPException) as raised:
        _client_answering(handler)._request("GET", "/internal/tenants/1/context/status")
    assert raised.value.status_code == expected_status
    assert raised.value.detail == expected_detail


def test_operational_unreachable_and_invalid_json(operational_url):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(HTTPException) as raised:
        _client_answering(refuse)._request("GET", "/x")
    assert raised.value.status_code == 503
    with pytest.raises(HTTPException) as raised:
        _client_answering(lambda request: httpx.Response(200, text="<html>"))._request("GET", "/x")
    assert raised.value.status_code == 502


# AGT-P2-01 — every call opened a new TCP connection; the pooled client is created once.
def test_operational_client_reuses_one_pooled_http_client(operational_url, monkeypatch):
    created = []
    real_client = httpx.Client

    def factory(**options):
        created.append(options)
        return real_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"success": True, "data": []})), **options)

    monkeypatch.setattr(operational_module.httpx, "Client", factory)
    client = OperationalContextClient()
    for _ in range(5):
        assert client.list_rules("1") == []
    assert len(created) == 1
    assert created[0]["limits"].max_keepalive_connections > 0
    client.close()
    assert client._http is None


# AGT-P2-02/03 — readiness leaked the internal Operational URL; request ids were reflected unchecked.
def test_ready_does_not_expose_internal_urls(monkeypatch):
    import app.main as main_module

    monkeypatch.setattr(main_module.settings, "persistence_mode", "operational")
    monkeypatch.setattr(operational_context_client, "ping", lambda: True)
    response = TestClient(app).get("/ready")
    assert response.status_code == 200
    assert "http" not in json.dumps(response.json()["data"])
    monkeypatch.setattr(operational_context_client, "ping", lambda: False)
    assert TestClient(app).get("/ready").status_code == 503
    assert TestClient(app).get("/health").json()["data"]["service"] == "kronflow-agent"


def test_request_ids_are_validated_and_forwarded(operational_url):
    seen = []
    client = _client_answering(lambda request: seen.append(request.headers.get("X-Request-ID")) or httpx.Response(200, json={"success": True, "data": {}}))
    probe = FastAPI()
    probe.middleware("http")(api_contract_middleware)

    @probe.get("/")
    def forward():
        return client.get_status("1")

    with TestClient(probe) as http:
        safe = http.get("/", headers={"X-Request-ID": "req-ABC.1:2"})
        unsafe = http.get("/", headers={"X-Request-ID": "x" * 300})
    assert safe.headers["X-Request-ID"] == "req-ABC.1:2"
    assert unsafe.headers["X-Request-ID"] != "x" * 300 and len(unsafe.headers["X-Request-ID"]) == 36
    assert seen == ["req-ABC.1:2", unsafe.headers["X-Request-ID"]]
    assert contracts.SERVICE_NAME == "agent"


# AGT-P2-04 — unbounded inputs reached Operational and the model.
def test_agent_inputs_are_bounded(operational_mode, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)
    client = TestClient(app)
    assert client.post("/api/v1/agent/simulate", json=_turn("x" * 16_001)).status_code == 422
    assert client.post("/api/v1/agent/simulate", json={**_turn(), "conversation_id": "c" * 181}).status_code == 422
    assert client.post("/api/v1/agent/rules", json={"name": "n", "content": "c" * 2001}).status_code == 422
    assert client.post("/api/v1/agent/rules", json={"name": "", "content": "c"}).status_code == 422
    assert client.post("/api/v1/setup-chat/sessions/s/messages", json={"content": "x" * 4001}).status_code == 422
    assert client.post("/api/v1/context/documents/upload", json={"title": "t", "filename": "f.txt", "content": "c", "status": "processing"}).status_code == 422
    assert client.patch("/api/v1/context/documents/1", json={"status": "error"}).status_code == 422
    oversized = client.post("/api/v1/agent/simulate", content=b"{" + b" " * 1_048_577, headers={"Content-Type": "application/json"})
    assert oversized.status_code == 413


def test_upload_file_form_fields_are_validated(operational_mode, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_current_principal, _manager)
    stored = []
    monkeypatch.setattr(operational_context_client, "create_document", lambda **kwargs: stored.append(kwargs))
    client = TestClient(app)
    files = {"file": ("perfil.txt", b"Empresa de prueba", "text/plain")}
    assert client.post("/api/v1/context/documents/upload-file", data={"title": "t", "status": "processing"}, files=files).status_code == 422
    assert client.post("/api/v1/context/documents/upload-file", data={"title": "t" * 221}, files=files).status_code == 422
    assert client.post("/api/v1/context/documents/upload-file", data={"title": "t", "priority": "-1"}, files=files).status_code == 422
    xlsx = {"file": ("datos.xlsx", b"PK", "application/vnd.ms-excel")}
    assert client.post("/api/v1/context/documents/upload-file", data={"title": "t"}, files=xlsx).status_code == 400
    assert stored == []


# AGT-P2-07 — template rendering was reachable without authentication.
def test_templates_require_a_signed_in_user():
    client = TestClient(app)
    assert client.get("/api/v1/context/templates").status_code == 401
    assert client.get("/api/v1/context/templates/11/download").status_code == 401


# AGT-P2-08 — the PII filter sat on the root *logger*, which never sees propagated records,
# and httpx logged every internal URL (WhatsApp conversation ids are phone numbers).
def test_logs_from_module_loggers_are_redacted_and_http_clients_are_quiet():
    import io
    import logging

    from app.core.logging import configure_logging, sanitize_log_text

    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        configure_logging()
        logging.getLogger("app.audit_probe").warning(
            "cliente ana@example.test GET /internal/tenants/1/context/conversations/56912345678/memory",
        )
        logging.getLogger("httpx").info("HTTP Request: GET http://operational/x/56912345678")
    finally:
        root.removeHandler(handler)
    output = buffer.getvalue()
    assert "ana@example.test" not in output and "56912345678" not in output
    assert "[REDACTED_EMAIL]" in output and "[REDACTED_PHONE]" in output
    assert "HTTP Request" not in output
    # Request ids, UUIDs, decimals and short numbers are kept.
    kept = "request_id=6f1c2a9e-1b2c-4d5e-8f90-123456789012 elapsed_ms=1234.5 status=200 tenant=7"
    assert sanitize_log_text(kept) == kept
