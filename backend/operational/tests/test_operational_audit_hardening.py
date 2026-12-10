"""Regression tests for the operational audit (backend/operational/audit/AUDIT.md).

Each test names the finding it pins. HTTP tests run against the real ``app.main:app``
middleware stack; the workflow test also uses a disposable PostgreSQL 18 cluster.
"""

import logging
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.contracts import api_contract_middleware, http_exception_handler, unhandled_exception_handler
from app.core.database import get_db
from app.core.logging_filters import RedactSecretsFilter, redact_secrets
from app.core.security import CurrentPrincipal, get_current_principal
from app.main import app
from app.public_models.tenant_runtime import TenantRuntime
from app.services.tenant_provisioning_service import apply_tenant_schema
from test_message_identity import PostgresCase


class _NoDatabase:
    """Stands in for a session: the paths under test must reject before any query."""

    def __getattr__(self, name):
        raise AssertionError(f"unexpected database access: {name}")


def _no_db():
    yield _NoDatabase()


class WebhookPayloadTests(unittest.TestCase):
    """OPS-P1-01: malformed webhook JSON returned 500 (``await request.json()`` unguarded)."""

    def setUp(self):
        app.dependency_overrides[get_db] = _no_db
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, raise_server_exceptions=False)

    def assert_bad_payload(self, response):
        self.assertEqual(response.status_code, 400, response.text)
        body = response.json()
        self.assertEqual(body["status"], 400)
        self.assertIn(body["error_code"], {
            "OPERATIONAL_400_INVALID_JSON_WEBHOOK_PAYLOAD",
            "OPERATIONAL_400_WEBHOOK_BODY_MUST_BE_A_JSON_OBJECT",
        })
        self.assertTrue(body["meta"]["request_id"])

    def test_every_signed_webhook_rejects_malformed_json_with_400(self):
        cases = [
            ("/api/v1/public/webhooks/commerce/shopify",
             {"X-Shopify-Shop-Domain": "shop.example", "X-Shopify-Webhook-Id": "w-1", "X-Shopify-Hmac-Sha256": "x"}),
            ("/api/v1/public/webhooks/commerce/mercadopago?account_id=acct-1",
             {"x-signature": "ts=1,v1=x", "x-request-id": "r-1"}),
            ("/api/v1/public/webhooks/voice/twilio", {"X-Twilio-Signature-256": "sha256=x"}),
            ("/api/v1/public/webhooks/meta/whatsapp", {"X-Hub-Signature-256": "sha256=x"}),
        ]
        for path, headers in cases:
            for body in (b"{not json", b"\xff\xfe", b"[1, 2]", b'"text"'):
                with self.subTest(path=path, body=body):
                    response = self.client.post(path, content=body, headers=headers | {"Content-Type": "application/json"})
                    self.assert_bad_payload(response)


class PublicBodyLimitTests(unittest.TestCase):
    """OPS-P1-02: unauthenticated routes buffered bodies of any size into memory."""

    def setUp(self):
        app.dependency_overrides[get_db] = _no_db
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_declared_oversized_body_is_rejected_before_the_handler(self):
        oversized = b"{" + b" " * (1_048_576 + 10) + b"}"
        for path in (
            "/api/v1/public/webhooks/meta/whatsapp",
            "/api/v1/public/webchat/wk_x/messages",
            "/api/v1/forms/tok/submissions",
            "/api/v1/integrations/leads",
        ):
            with self.subTest(path=path):
                response = self.client.post(path, content=oversized, headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 413)
                self.assertEqual(response.json()["error_code"], "OPERATIONAL_413_REQUEST_BODY_EXCEEDS_THE_SIZE_LIMIT")

    def test_chunked_oversized_body_is_rejected(self):
        def chunks():
            for _ in range(20):
                yield b" " * 65_536

        response = self.client.post(
            "/api/v1/public/webhooks/voice/twilio", content=chunks(), headers={"Content-Type": "application/json"}
        )
        self.assertEqual(response.status_code, 413)

    def test_small_bodies_still_reach_the_handler(self):
        response = self.client.post(
            "/api/v1/public/webhooks/voice/twilio", content=b"{}", headers={"Content-Type": "application/json"}
        )
        # Reaches the service: AccountSid/CallSid validation happens before any query.
        self.assertEqual(response.status_code, 422)

    def test_authenticated_routes_keep_their_own_limits(self):
        # Attachment upload allows 10 MB and is not under the public prefixes.
        response = self.client.post("/api/v1/attachments/upload", content=b" " * (1_048_576 + 10))
        self.assertNotEqual(response.status_code, 413)


class ErrorEnvelopeTests(unittest.TestCase):
    """OPS-P1-03 / OPS-P2-02: dict details and unhandled errors."""

    def _app(self):
        probe = FastAPI()
        probe.middleware("http")(api_contract_middleware)
        probe.add_exception_handler(HTTPException, http_exception_handler)
        probe.add_exception_handler(Exception, unhandled_exception_handler)

        @probe.get("/dict")
        def dict_detail():
            raise HTTPException(422, detail={"message": "Workflow validation failed", "errors": ["Node 'a' is unreachable"]})

        @probe.get("/boom")
        def boom():
            raise RuntimeError("connection to db-internal-host:5432 refused")

        @probe.get("/limited")
        def limited():
            raise HTTPException(429, detail="Too many", headers={"Retry-After": "30"})

        return TestClient(probe, raise_server_exceptions=False)

    def test_dict_detail_becomes_readable_text_and_field_errors(self):
        body = self._app().get("/dict").json()
        self.assertEqual(body["detail"], "Workflow validation failed")
        self.assertEqual(body["error_code"], "OPERATIONAL_422_WORKFLOW_VALIDATION_FAILED")
        self.assertEqual(body["errors"], [{"field": None, "code": "invalid", "message": "Node 'a' is unreachable"}])
        self.assertNotIn("{", body["detail"])

    def test_unhandled_error_is_an_enveloped_500_without_internal_text(self):
        with self.assertLogs("app.request", level="ERROR") as logs:
            response = self._app().get("/boom", headers={"X-Request-ID": "req-123"})
        self.assertEqual(response.status_code, 500)
        body = response.json()
        self.assertEqual(body["error_code"], "OPERATIONAL_500_INTERNAL_ERROR")
        self.assertEqual(body["meta"]["request_id"], "req-123")
        self.assertEqual(response.headers["X-Request-ID"], "req-123")
        self.assertNotIn("db-internal-host", response.text)
        self.assertIn("request_id=req-123", logs.output[0])
        self.assertNotIn("db-internal-host", logs.output[0])

    def test_exception_headers_are_preserved(self):
        response = self._app().get("/limited")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "30")


class RequestIdTests(unittest.TestCase):
    """OPS-P2-03: caller IDs were echoed unbounded into headers, envelopes and logs."""

    def setUp(self):
        self.client = TestClient(app)

    def test_well_formed_id_is_echoed(self):
        response = self.client.get("/healthz", headers={"X-Request-ID": "abc-123:def.ghi_1"})
        self.assertEqual(response.headers["X-Request-ID"], "abc-123:def.ghi_1")

    def test_unsafe_or_oversized_ids_are_replaced(self):
        for value in ("a" * 129, "bad id", "x<script>", "a\tb"):
            with self.subTest(value=value):
                response = self.client.get("/healthz", headers={"X-Request-ID": value, "X-Correlation-ID": value})
                self.assertNotEqual(response.headers["X-Request-ID"], value)
                self.assertEqual(len(response.headers["X-Request-ID"]), 36)
                self.assertEqual(response.headers["X-Correlation-ID"], response.headers["X-Request-ID"])


class WebchatCorsTests(unittest.TestCase):
    """OPS-P1-04: embedded widgets could not pass the dashboard-only CORS preflight."""

    def setUp(self):
        self.client = TestClient(app)

    def test_preflight_from_customer_site_is_allowed_without_credentials(self):
        response = self.client.options(
            "/api/v1/public/webchat/wk_demo/messages",
            headers={
                "Origin": "https://shop.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-webchat-session",
            },
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "https://shop.example")
        self.assertIn("X-Webchat-Session", response.headers["Access-Control-Allow-Headers"])
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)

    def test_rest_of_api_keeps_the_dashboard_allowlist(self):
        response = self.client.options(
            "/api/v1/leads",
            headers={"Origin": "https://shop.example", "Access-Control-Request-Method": "GET"},
        )
        self.assertNotEqual(response.headers.get("Access-Control-Allow-Origin"), "https://shop.example")

    def test_widget_origin_is_still_enforced_by_the_endpoint(self):
        app.dependency_overrides[get_db] = _no_db
        self.addCleanup(app.dependency_overrides.clear)
        with patch("app.api.v1.webchat.create_webchat_session",
                   side_effect=HTTPException(403, "Origin is not authorized for this webchat widget")):
            response = self.client.post(
                "/api/v1/public/webchat/wk_demo/sessions", json={}, headers={"Origin": "https://evil.example"}
            )
        self.assertEqual(response.status_code, 403)
        # Readable by the page so it can show the error, but carries no credentials.
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "https://evil.example")
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)


class LogRedactionTests(unittest.TestCase):
    """OPS-P1-05: the media-stream credential in ``?api_key=`` reached uvicorn logs."""

    def test_uvicorn_websocket_line_is_redacted(self):
        record = logging.LogRecord(
            "uvicorn.error", logging.INFO, __file__, 1, '%s - "WebSocket %s" [accepted]',
            ("127.0.0.1:5000", "/api/v1/voice/media-stream/7?api_key=kf_live_abc&x=1"), None,
        )
        RedactSecretsFilter().filter(record)
        line = record.getMessage()
        self.assertNotIn("kf_live_abc", line)
        self.assertIn("api_key=[REDACTED]&x=1", line)

    def test_filters_are_installed_on_uvicorn_loggers(self):
        for name in ("uvicorn.error", "uvicorn.access"):
            self.assertTrue(any(isinstance(f, RedactSecretsFilter) for f in logging.getLogger(name).filters), name)

    def test_redaction_leaves_ordinary_text(self):
        self.assertEqual(redact_secrets("GET /api/v1/leads?limit=5"), "GET /api/v1/leads?limit=5")


class PublicFormRateLimitTests(unittest.TestCase):
    """OPS-P1-07: anonymous form submissions had no cap; fresh idempotency keys created unbounded leads."""

    def test_submissions_per_form_and_client_are_capped(self):
        from types import SimpleNamespace

        import app.api.v1.capture as capture_api
        from app.core.rate_limit import IngestRateLimiter

        app.dependency_overrides[get_db] = _no_db
        self.addCleanup(app.dependency_overrides.clear)
        accepted = {"capture_id": 1, "status": "accepted", "duplicate": False, "contact_id": 1, "lead_id": 1}
        form = SimpleNamespace(id=41)
        with patch.object(capture_api, "_FORM_LIMITER", IngestRateLimiter("", window_seconds=60)), \
             patch.object(capture_api, "resolve_public_form", return_value=(object(), form)), \
             patch.object(capture_api, "capture_lead", return_value=accepted) as capture:
            client = TestClient(app)
            statuses = [
                client.post("/api/v1/forms/tok/submissions", json={"name": "Ana", "email": f"a{i}@example.test"},
                            headers={"Idempotency-Key": f"k-{i}"}).status_code
                for i in range(12)
            ]
            blocked = client.post("/api/v1/forms/tok/submissions", json={"name": "Ana", "email": "z@example.test"})

        self.assertEqual(statuses[:10], [202] * 10)
        self.assertEqual(statuses[10:], [429, 429])
        self.assertEqual(capture.call_count, 10)
        self.assertEqual(blocked.headers["Retry-After"], "60")
        self.assertEqual(blocked.json()["error_code"], "OPERATIONAL_429_FORM_SUBMISSION_RATE_LIMIT_EXCEEDED")


class RevocationRedisTests(unittest.TestCase):
    """OPS-P0-02: revocation markers were read from operational's own Redis DB, not auth's."""

    def test_revocation_reads_the_dedicated_url_and_falls_back_to_redis_url(self):
        from app.core import security
        from app.core.config import Settings

        class Recorder:
            def mget(self, keys):
                return [None] * len(keys)

        claims = {"jti": "j", "user_id": "1", "tenant_id": "2", "iat": 1}
        cases = [
            (Settings(redis_url="redis://redis:6379/2", jwt_revocation_redis_url="redis://redis:6379/0"), "redis://redis:6379/0"),
            (Settings(redis_url="redis://redis:6379/2", jwt_revocation_redis_url=""), "redis://redis:6379/2"),
        ]
        for settings, expected in cases:
            with self.subTest(expected=expected), \
                 patch.object(security, "_get_revocation_redis", return_value=Recorder()) as get_client:
                self.assertFalse(security.is_jwt_revoked(claims, settings))
                get_client.assert_called_once_with(expected)


class WorkflowPublishErrorTests(PostgresCase):
    """OPS-P1-03 end to end: publishing an invalid draft returned a Python repr as ``detail``."""

    def test_invalid_publish_returns_readable_errors(self):
        schema = "tenant_audit_wf"
        with Session(self.engine) as db:
            apply_tenant_schema(db, schema)
            db.add(TenantRuntime(auth_tenant_id=9701, tenant_slug=schema, schema_name=schema, tenant_code=schema,
                                 ingest_key_hash="unused", plan="pro", status="active"))
            db.commit()

        def real_db():
            with Session(self.engine) as db:
                yield db

        manager = CurrentPrincipal("7", 9701, "1", ["MANAGER"], ["crm.manage", "users.read"], {}, {})
        app.dependency_overrides.update({get_db: real_db, get_current_principal: lambda: manager})
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)

        created = client.post("/api/v1/workflows", json={
            "name": "Sin salida",
            "trigger_event_type": "lead.created",
            "graph": {"nodes": [{"id": "e1", "type": "end", "label": "Fin"}], "edges": []},
        })
        self.assertEqual(created.status_code, 201, created.text)
        workflow = created.json()["data"]

        response = client.post(f"/api/v1/workflows/{workflow['id']}/publish",
                               json={"expected_version": workflow["draft_version"]})
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["detail"], "Workflow validation failed")
        self.assertEqual(body["error_code"], "OPERATIONAL_422_WORKFLOW_VALIDATION_FAILED")
        self.assertTrue(body["errors"])
        self.assertTrue(all(isinstance(item["message"], str) and item["message"] for item in body["errors"]))
        self.assertNotIn("'message'", response.text)


if __name__ == "__main__":
    unittest.main()
