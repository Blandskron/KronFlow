from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from fastapi import HTTPException, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import sessionmaker
from test_message_identity import PostgresCase
from app.api.internal.tenants import router
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services import tenant_lifecycle as lc


class LifecycleTests(PostgresCase):
    def setUp(self):
        self.settings = Settings(
            _env_file=None,
            tenant_lifecycle_enabled=True,
            tenant_lifecycle_demo=True,
            internal_token="synthetic",
            baileys_service_url="http://connector.invalid",
        )
        self.factory = sessionmaker(bind=self.engine)

    def send(self, tenant, op, key="same", **payload):
        with self.factory() as db:
            return lc.submit(
                db, self.settings, tenant, key, lc.Command(operation=op, **payload)
            )

    def provision(self, tenant):
        return self.send(tenant, "provision", slug=f"work-{tenant}", plan="starter")

    def test_atomic_receipt(self):
        with patch.object(lc, "finish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.provision(401)
        with self.factory() as db:
            self.assertIsNone(lc.runtime_for(db, 401))
            self.assertIsNone(db.scalar(select(lc.Job).where(lc.Job.tenant_id == 401)))
        self.assertTrue(self.provision(401)["created"])

    def test_demo_rotation_isolation_and_purge(self):
        a = self.provision(402)["runtime"]["schema_name"]
        b = self.provision(403)["runtime"]["schema_name"]
        self.assertNotEqual(a, b)
        self.assertIsNone(self.provision(402)["ingest_key"])
        with self.assertRaises(HTTPException):
            self.send(402, "provision", slug="changed", plan="pro")
        self.assertTrue(self.send(402, "demo")["seeded"])
        self.assertFalse(self.send(402, "demo")["seeded"])
        self.assertFalse(self.send(402, "demo", "second")["seeded"])
        self.assertTrue(self.send(402, "rotate")["ingest_key"])
        with self.factory() as db:
            digest = lc.runtime_for(db, 402).ingest_key_hash
        with self.assertRaises(HTTPException):
            self.send(402, "rotate")
        with self.factory() as db:
            self.assertEqual(digest, lc.runtime_for(db, 402).ingest_key_hash)
        self.send(402, "suspend")
        for op in ("activate", "rotate", "demo", "start"):
            with self.assertRaises(HTTPException):
                self.send(402, op, "blocked")
        with patch.object(lc, "connector", return_value={"status": "disconnected"}):
            self.assertEqual(lc.retry_connectors(self.factory, self.settings), 1)
        self.send(402, "activate")
        self.settings.baileys_service_url = ""
        self.send(402, "suspend", "second")
        now = datetime.now(UTC)
        pending = now - timedelta(days=31)
        with self.assertRaises(HTTPException):
            self.send(
                402,
                "purge",
                pending_purge_at=pending,
                purge_after=now + timedelta(days=1),
            )
        for _ in range(2):
            self.assertTrue(
                self.send(402, "purge", pending_purge_at=pending, purge_after=now)[
                    "purged"
                ]
            )
        self.assertFalse(inspect(self.engine).has_schema(a))
        self.assertTrue(inspect(self.engine).has_schema(b))
        with self.assertRaises(HTTPException):
            self.provision(402)

    def test_lost_ack_and_restart(self):
        self.provision(404)
        with patch.object(
            lc,
            "connector",
            side_effect=[
                {"status": "disconnected"},
                HTTPException(503),
                {"status": "connecting"},
            ],
        ) as remote:
            with self.assertRaises(HTTPException):
                self.send(404, "start")
            with self.factory.begin() as db:
                job = db.scalar(
                    select(lc.Job).where(
                        lc.Job.tenant_id == 404, lc.Job.operation == "start"
                    )
                )
                self.assertEqual(job.state, "pending")
                job.available_at = datetime.now(UTC)
            self.assertEqual(lc.retry_connectors(self.factory, self.settings), 1)
            self.assertEqual(lc.retry_connectors(self.factory, self.settings), 0)
            self.assertEqual(
                [c.args[-1] for c in remote.call_args_list], ["GET", "POST", "GET"]
            )

    def test_internal_only(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_settings] = lambda: self.settings

        def session():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = session
        client = TestClient(app)
        url = "/internal/tenants/405/lifecycle"
        headers = {"X-Internal-Token": "synthetic", "Idempotency-Key": "first"}
        payload = {"operation": "provision", "plan": "pro", "slug": "workspace"}
        self.assertEqual(client.post(url, json=payload).status_code, 401)
        self.assertEqual(
            client.post(
                url, headers=headers, json=dict(payload, schema_name="other")
            ).status_code,
            422,
        )
        self.assertEqual(
            client.post(url, headers=headers, json=payload).status_code, 200
        )
        self.assertEqual(
            client.post("/internal/tenants/405/suspend", headers=headers).status_code,
            409,
        )
        self.assertEqual(
            client.post(url, headers=headers, json={"operation": "purge"}).status_code,
            403,
        )
        self.settings.tenant_lifecycle_paused = True
        self.assertEqual(
            client.post(url, headers=headers, json=payload).status_code, 503
        )

    def test_concurrent_provision(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.provision, [406, 406]))
        self.assertEqual(sum(result["created"] for result in results), 1)
        self.assertEqual(sum(bool(result["ingest_key"]) for result in results), 1)

    def test_suspend_supersedes_pending_start(self):
        self.provision(407)
        with patch.object(lc, "connector", side_effect=HTTPException(503)):
            with self.assertRaises(HTTPException):
                self.send(407, "start")
        self.send(407, "suspend")
        self.settings.tenant_lifecycle_paused = True
        self.assertEqual(lc.retry_connectors(self.factory, self.settings), 0)
        self.settings.tenant_lifecycle_paused = False
        with patch.object(
            lc,
            "connector",
            return_value={"status": "disconnected"},
        ) as remote:
            self.assertEqual(lc.retry_connectors(self.factory, self.settings), 1)
            self.assertEqual(
                [c.args[-1] for c in remote.call_args_list], ["DELETE"]
            )
        self.send(407, "activate")
        with self.assertRaises(HTTPException):
            self.send(407, "start")
