"""One id per operation, JSON logs without personal data, worker heartbeat and queue metrics (A-02)."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core import outbound
from app.core.config import Settings, get_settings
from app.core.contracts import job_scope
from app.core.database import get_db
from app.core.json_logs import FIELDS, JsonFormatter, safe_trace_id, trace_scope
from app.core.pii_log_filter import sanitize_log_line
from app.main import app
from app.public_models.tenant_runtime import TenantRuntime
from app.public_models.worker_heartbeat import WorkerHeartbeat
from app.schemas.ingest import ConsentIn
from app.services import webchat_service
from app.services.action_outbox_service import enqueue_outbox_action
from app.services.ai_extensions_service import enqueue_external_notification
from app.services.conversation_control_service import claim_conversation, send_human_reply
from app.services.ingest_service import save_consent
from app.services.outbox_dispatcher import StdlibOutboxTransport, run_worker_cycle
from app.services.tenant_data import bind_tenant_session
from app.services.worker_heartbeat import STALE_AFTER_SECONDS, Heartbeat
from app.tenant_models.action_outbox import ActionOutboxJob
from app.tenant_models.domain_events import DomainEvent
from app.tenant_models.operations import Cliente, Conversation
from test_message_identity import PostgresCase

BACKEND = Path(__file__).resolve().parents[2]
PHONE = "12025550138"
EMAIL = "ana@example.test"
BRIDGE = "synthetic-bridge"
INTERNAL = "synthetic-internal"
LINE_KEYS = {"time", "level", "service", "logger", "message", "exception", *FIELDS}


@contextmanager
def captured_lines():
    """What the service would write to stdout, parsed; `lines` is filled on exit."""
    buffer, lines = io.StringIO(), []
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter("operational", sanitize_log_line))
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
        lines.extend(json.loads(line) for line in buffer.getvalue().splitlines())


@contextmanager
def fake_service(reply):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append(dict(self.headers))
            body = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


class LogLineTests(unittest.TestCase):
    def test_fields_are_closed_and_personal_data_is_redacted(self):
        token = "Bearer " + "a" * 30
        with captured_lines() as lines, trace_scope(request_id="r-1", correlation_id="c-1", tenant_id=7):
            logging.getLogger("probe").warning(
                "cliente %s tel %s y +%s %s url=/x?api_key=secreto-1", EMAIL, PHONE, PHONE, token,
                extra={"route": f"/x/{PHONE}", "phone": PHONE, "customer": EMAIL},
            )
            try:
                raise ValueError(f"[parameters: {EMAIL} {PHONE}]")
            except ValueError:
                logging.getLogger("probe").exception("failed")
        text = json.dumps(lines)
        for private in (EMAIL, PHONE, "a" * 30, "secreto-1"):
            self.assertNotIn(private, text)
        self.assertLessEqual({key for line in lines for key in line}, LINE_KEYS)
        self.assertEqual((lines[0]["request_id"], lines[0]["correlation_id"], lines[0]["tenant_id"]), ("r-1", "c-1", "7"))
        self.assertTrue(lines[1]["exception"].endswith("ValueError"))
        self.assertIn("test_trace_and_signals.py", lines[1]["exception"])

    def test_malformed_ids_are_replaced(self):
        for value in (None, "", "x" * 129, EMAIL, "a b", 'a"b', "a\nb", PHONE, "56912345678"):
            self.assertIsNone(safe_trace_id(value), value)
        for value in (str(uuid4()), "req-ABC.1:2", "202612"):
            self.assertEqual(safe_trace_id(value), value)
        with captured_lines() as lines:
            response = TestClient(app).get("/not-a-route", headers={"X-Request-ID": PHONE, "X-Correlation-ID": "a b"})
        self.assertRegex(response.headers["X-Request-ID"], r"^[0-9a-f-]{36}$")
        self.assertEqual(response.headers["X-Correlation-ID"], response.headers["X-Request-ID"])
        line = next(line for line in lines if line["message"] == "request_completed")
        self.assertEqual((line["route"], line["status"], line["request_id"]), ("unmatched", 404, response.headers["X-Request-ID"]))

    @unittest.skipUnless((BACKEND / "agent").is_dir() and (BACKEND / "mail").is_dir(), "Needs the whole repository")
    def test_services_share_the_same_files(self):
        def source(*parts):
            return BACKEND.joinpath(*parts).read_text(encoding="utf-8")

        self.assertEqual(source("operational", "app", "core", "json_logs.py"), source("agent", "app", "core", "json_logs.py"))
        self.assertEqual(source("operational", "app", "core", "json_logs.py"), source("mail", "app", "json_logs.py"))
        self.assertEqual(source("operational", "app", "core", "json_logs.py"), source("bff", "app", "json_logs.py"))
        self.assertEqual(source("operational", "app", "core", "http_metrics.py"), source("agent", "app", "core", "http_metrics.py"))


class OutboundTraceTests(unittest.TestCase):
    def test_webchat_sends_the_visitors_ids_to_the_agent(self):
        reply = {"success": True, "data": {"reply": {"type": "text", "content": "Hola"}}}
        with fake_service(reply) as (url, seen), trace_scope(request_id="r-9", correlation_id="c-9"), \
                patch.object(webchat_service, "get_settings", lambda: Settings(_env_file=None, agent_core_url=url, agent_service_token=INTERNAL)):
            answer = webchat_service._default_reply(
                SimpleNamespace(agent_id=4), SimpleNamespace(auth_tenant_id=7),
                SimpleNamespace(conversation_id=41, client_id=12, visitor_name=None), "Hola",
            )
        self.assertEqual(answer, "Hola")
        self.assertEqual((seen[0]["X-Request-ID"], seen[0]["X-Correlation-ID"]), ("r-9", "c-9"))

    def test_third_parties_never_receive_the_ids(self):
        sent = []
        with patch.object(outbound, "_exchange", lambda *args: sent.append(args[4])), \
                patch.object(outbound, "resolve_public", lambda host, port: ["203.0.113.7"]), \
                trace_scope(request_id="r-9", correlation_id="c-9"):
            outbound.request_external("POST", "https://hooks.example.com/in", payload={})
        self.assertEqual(len(sent), 1)
        self.assertNotIn("X-Correlation-ID", sent[0] or {})


class TraceAndSignalsTests(PostgresCase):
    def setUp(self):
        self.factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)

        def database():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        environment = patch.dict(os.environ, {"BAILEYS_INTERNAL_TOKEN": BRIDGE, "OPERATOR_TOKEN": INTERNAL})
        environment.start()
        self.addCleanup(get_settings.cache_clear)
        self.addCleanup(environment.stop)
        get_settings.cache_clear()
        self.client = TestClient(app)

    def seed(self):
        """A tenant of its own; earlier ones stop counting in the queue metrics."""
        self.context = self.tenant()
        self.auth_id = int(uuid4().int % 10**8) + 1
        with Session(self.engine) as db:
            db.execute(update(TenantRuntime).values(status="suspended"))
            db.add(TenantRuntime(
                auth_tenant_id=self.auth_id, tenant_slug=self.context.schema_name, schema_name=self.context.schema_name,
                tenant_code=self.context.schema_name, ingest_key_hash="unused", plan="free", status="active",
            ))
            db.commit()
        self.context = type(self.context)(**{**self.context.__dict__, "auth_tenant_id": self.auth_id})

    def metrics(self, **headers):
        response = self.client.get("/internal/metrics", headers={"X-Internal-Token": INTERNAL, **headers})
        self.assertEqual(response.status_code, 200, response.text)
        return response.text

    def test_whatsapp_message_is_rebuilt_from_one_id(self):
        self.seed()
        with Session(self.engine) as db:
            save_consent(db, self.context, ConsentIn(phone=PHONE, accepted=True))
        correlation = str(uuid4())
        bridge = {"X-KronFlow-Tenant": str(self.auth_id), "X-Baileys-Token": BRIDGE, "X-Correlation-ID": correlation}
        base = "/api/v1/ingest/whatsapp"

        def call(path, payload):
            response = self.client.post(f"{base}/{path}", json=payload, headers={**bridge, "X-Request-ID": str(uuid4())})
            self.assertLess(response.status_code, 300, response.text)
            return response.json()["data"]

        with captured_lines() as lines:
            consent = self.client.get(f"{base}/consent", params={"phone": PHONE}, headers=bridge)
            self.assertEqual(consent.status_code, 200)
            call("turns/enqueue", {
                "external_message_id": f"baileys:{PHONE}:KEY1", "provider_message_id": "KEY1", "external_thread_id": PHONE,
                "phone": PHONE, "direction": "inbound", "body": f"Soy Ana, {EMAIL}", "channel": "whatsapp",
                "sent_at": datetime.now(timezone.utc).isoformat(), "account_key": "a" * 64,
                "recipient_jid": f"{PHONE}@s.whatsapp.net",
            })
            job = call("turns/next", {"account_key": "a" * 64})["job"]
            # The connector derives the same id again from this value after a restart.
            self.assertEqual(job["external_message_id"], f"baileys:{PHONE}:KEY1")
            turn, token = job["turn_id"], {"claim_token": job["claim_token"]}
            call(f"turns/{turn}/prepare", {**token, "reply_body": "Respuesta", "requires_human": False})
            call(f"turns/{turn}/begin-send", {**token, "provider_message_id": "OUT1"})
            call(f"turns/{turn}/complete", {**token, "provider_message_id": "OUT1", "sent_at": datetime.now(timezone.utc).isoformat()})

        requests = [line for line in lines if line["message"] == "request_completed"]
        self.assertEqual([line["route"].rsplit("/", 1)[-1] for line in requests],
                         ["consent", "enqueue", "next", "prepare", "begin-send", "complete"])
        self.assertEqual(requests[1]["route"], f"{base}/turns/enqueue")
        self.assertEqual({line["correlation_id"] for line in requests}, {correlation})
        self.assertEqual({line["tenant_id"] for line in requests}, {str(self.auth_id)})
        self.assertEqual(len({line["request_id"] for line in requests}), 6)
        with Session(self.engine) as db:
            bind_tenant_session(db, self.context.schema_name)
            traced = set(db.scalars(select(DomainEvent.event_type).where(DomainEvent.correlation_id == correlation)))
        self.assertIn("message.inbound.received", traced)
        self.assert_no_personal_data(json.dumps(lines) + self.metrics())

    def assert_no_personal_data(self, text):
        for private in (PHONE, EMAIL, "Ana", BRIDGE, INTERNAL, "Respuesta"):
            self.assertNotIn(private, text)
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.\w+", text))

    def test_worker_keeps_the_id_of_the_request_that_queued_the_job(self):
        self.seed()
        with Session(self.engine) as db:
            bind_tenant_session(db, self.context.schema_name)
            db.add_all([
                Cliente(id=1, rut="r1", nombre="Ana", whatsapp_id=PHONE, consentimiento_datos=True),
                Conversation(id=1, session_id=PHONE, message={"channel": "whatsapp"}),
            ])
            db.commit()
            reply_id, mail_id = str(uuid4()), "mail-op-1"
            with job_scope(reply_id, self.auth_id):
                claim_conversation(db, self.context, 1, actor_user_id="op-1", expected_version=1)
                send_human_reply(db, self.context, 1, actor_user_id="op-1", body="Hola", idempotency_key="hr-1")
            with trace_scope(request_id="r", correlation_id=mail_id):
                enqueue_external_notification(
                    db, self.context, dedup_key="n-1", event_type="handoff", channel="email",
                    recipient=EMAIL, payload={"c": 1}, actor_user_id="sys",
                )
        with fake_service({"status": "sent", "provider_message_id": "wa-1", "message_id": "m-1"}) as (url, seen), \
                captured_lines() as lines:
            settings = Settings(
                _env_file=None, baileys_service_url=url, baileys_service_token=BRIDGE,
                mail_gateway_url=url, mail_internal_api_key="synthetic-mail",
            )
            beats = []
            summary = run_worker_cycle(
                self.factory, settings=settings, transport=StdlibOutboxTransport(settings), on_progress=lambda: beats.append(1),
            )
        self.assertEqual(summary["completed"], 2, summary)
        self.assertEqual({call["X-Correlation-ID"] for call in seen}, {reply_id, mail_id})
        self.assertEqual(len({call["X-Request-ID"] for call in seen}), 2)
        jobs = {line["correlation_id"]: line for line in lines if line["message"].startswith("outbox_job")}
        self.assertEqual(set(jobs), {reply_id, mail_id})
        self.assertIn("conversation.human_reply.send outcome=completed", jobs[reply_id]["message"])
        self.assertEqual(jobs[reply_id]["tenant_id"], str(self.auth_id))
        self.assertEqual(len(beats), 3)  # one per tenant and one before each job
        self.assert_no_personal_data(json.dumps(lines))

    def test_unknown_and_late_jobs_are_visible(self):
        self.seed()
        now = datetime.now(timezone.utc)
        with Session(self.engine) as db:
            for key, state, available in (
                ("late", "pending", now - timedelta(minutes=5)),
                ("scheduled", "pending", now + timedelta(days=2)),
                ("lost", "unknown", now - timedelta(days=9)),
                ("done", "completed", now - timedelta(days=9)),
            ):
                job, _ = enqueue_outbox_action(
                    db, self.context, action_type="webhook.deliver", idempotency_key=key,
                    payload={"recipient": EMAIL}, available_at=available,
                )
                job.state = state
            enqueue_outbox_action(db, self.context, action_type=f"custom.{PHONE}", idempotency_key="odd", payload={})
            db.commit()
        text = self.metrics()
        self.assertIn('kronflow_jobs{kind="webhook.deliver",state="unknown"} 1\n', text)
        self.assertIn('kronflow_jobs{kind="webhook.deliver",state="pending"} 2\n', text)
        self.assertIn('kronflow_jobs{kind="other",state="pending"} 1\n', text)
        self.assertNotIn("completed", text)
        self.assertIn("kronflow_queue_read_failures 0\n", text)
        age = float(re.search(r'oldest_due_seconds\{kind="webhook.deliver"\} ([\d.]+)', text).group(1))
        self.assertTrue(299 < age < 330, age)
        self.assert_no_personal_data(text)

    def test_a_stopped_worker_shows_in_under_a_minute(self):
        self.assertLess(STALE_AFTER_SECONDS, 55)
        with Session(self.engine) as db:
            db.query(WorkerHeartbeat).delete()
            db.commit()
        up = 'kronflow_worker_up{worker="operational-worker"} '
        self.assertIn(up + "0\n", self.metrics())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "beat"
            heartbeat = Heartbeat(self.factory, path)
            heartbeat.beat()
            heartbeat.cycle_finished()
            self.assertTrue(path.exists())
        text = self.metrics()
        self.assertIn(up + "1\n", text)
        self.assertNotIn("last_cycle_age", text)  # written at most every five seconds
        with Session(self.engine) as db:
            db.execute(update(WorkerHeartbeat).values(beat_at=WorkerHeartbeat.beat_at - timedelta(seconds=STALE_AFTER_SECONDS + 1)))
            db.commit()
        self.assertIn(up + "0\n", self.metrics())

    def test_a_broken_heartbeat_does_not_stop_the_worker(self):
        def broken():
            from sqlalchemy.exc import OperationalError
            raise OperationalError("select", {}, Exception("down"))

        with captured_lines() as lines:
            Heartbeat(broken, Path(tempfile.gettempdir()) / "missing-directory" / "beat").beat()
        self.assertEqual({line["message"] for line in lines},
                         {"worker_heartbeat outcome=file_unavailable", "worker_heartbeat outcome=database_unavailable"})

    def test_metrics_need_the_internal_token_and_can_be_disabled(self):
        for headers in ({}, {"X-Internal-Token": "wrong"}, {"Authorization": "Bearer x"}):
            self.assertEqual(self.client.get("/internal/metrics", headers=headers).status_code, 401)
        self.client.get("/healthz")
        self.assertIn('kronflow_http_requests_total{method="GET",route="/healthz",status="200"}', self.metrics())
        with patch.dict(os.environ, {"METRICS_ENABLED": "false"}):
            get_settings.cache_clear()
            self.assertEqual(self.client.get("/internal/metrics", headers={"X-Internal-Token": INTERNAL}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
