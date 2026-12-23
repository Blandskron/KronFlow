"""MAIL-20: a permanent bounce or a complaint suppresses the contact in the tenant that sent the email."""

import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.main import app
from app.public_models.email_delivery import EmailDelivery
from app.public_models.tenant_runtime import TenantRuntime
from app.services.campaign_service import approve_campaign, create_campaign, create_template_with_version
from app.services.channel_connection_service import create_channel_connection, send_conversation_email
from app.services.consent_authorization_service import record_consent_decision
from app.services.email_event_service import forget_old_emails, remember_email
from app.services.outbox_dispatcher import TransportResult, dispatch_tenant_outbox_batch
from app.services.tenant_data import bind_tenant_session
from app.services.tenant_provisioning_service import purge_tenant_schema
from app.tenant_models.campaigns import CampaignRecipient
from app.tenant_models.consent_ledger import ContactSuppression
from app.tenant_models.contact_capture import ContactPoint
from app.tenant_models.operations import Cliente, Conversation, Message
from test_message_identity import PostgresCase
import test_outbox_worker_and_unsubscribe as outbox

T0, FakeOutboxTransport = outbox.T0, outbox.FakeOutboxTransport
ADDRESS = "misma@example.test"
SETTINGS = Settings(_env_file=None, internal_token="auth-example", mail_caller_token="mail-example", agent_caller_token="agent-example")


class EmailEventTests(PostgresCase):
    seed = outbox.OutboxWorkerAndUnsubscribeTests._seed_tenant

    def setUp(self):
        def database():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides.update({get_db: database, get_settings: lambda: SETTINGS})
        self.addCleanup(app.dependency_overrides.clear)
        self.http = TestClient(app, raise_server_exceptions=False)

    def event(self, message_id, kind="bounced", event_id=None, token="mail-example"):
        body = {
            "event_id": event_id or f"evt-{kind}-{message_id}", "event_type": kind, "message_id": message_id,
            "occurred_at": (T0 + timedelta(minutes=1)).isoformat(),
        }
        return self.http.post("/internal/email-events", json=body, headers={"X-Internal-Token": token})

    def tenant_with_contact(self, schema, auth_id):
        tenant = self.seed(schema, auth_id)
        with Session(self.engine) as db:
            bind_tenant_session(db, schema)
            db.add_all([Cliente(id=1, rut="r1", nombre="Uno", email=ADDRESS), Conversation(id=1, session_id="s1", message={"channel": "whatsapp"})])
            db.flush()
            db.add(ContactPoint(id=1, client_id=1, point_type="email", normalized_value=ADDRESS, status="active", verified=True))
            db.commit()
            record_consent_decision(
                db, tenant, client_id=1, channel="email", destination=ADDRESS, purpose="marketing", granted=True,
                effective_at=T0, recorded_at=T0, source="form",
            )
            connection = create_channel_connection(
                db, tenant, channel="email", provider="resend", sender_address="news@acme.test", display_name="Acme",
                verified=True, sandbox_only=False, provider_secret="synthetic", actor_user_id="admin", now=T0,
            )["id"]
        return tenant, connection

    def campaign(self, tenant, connection, name, message_id, now):
        """Returns how many emails left and the status of its recipient, if it has one."""
        transport = FakeOutboxTransport()
        transport.email_responses = [TransportResult(200, body={"message_id": message_id})]
        with Session(self.engine) as db:
            template = create_template_with_version(
                db, tenant, name=name, channel="email", subject="Hola", body_text="Texto", approve_immediately=True, actor_user_id="admin", now=now,
            )
            created = create_campaign(
                db, tenant, name=name, channel="email", purpose="marketing", template_version_id=template["template_version_id"],
                connection_id=connection, actor_user_id="admin", now=now,
            )
            approve_campaign(db, tenant, created["id"], expected_version=1, actor_user_id="admin", now=now)
            dispatch_tenant_outbox_batch(db, tenant, settings=SETTINGS, transport=transport, limit=5, now=now)
        return len(transport.email_calls), self.recipient(tenant, message_id)

    def recipient(self, tenant, message_id):
        with Session(self.engine) as db:
            bind_tenant_session(db, tenant.schema_name)
            return db.scalar(select(CampaignRecipient.status).where(CampaignRecipient.provider_message_id == message_id))

    def suppressions(self, tenant):
        with Session(self.engine) as db:
            bind_tenant_session(db, tenant.schema_name)
            return [tuple(row) for row in db.execute(select(ContactSuppression.destination, ContactSuppression.reason).order_by(ContactSuppression.id))]

    def test_a_bounce_excludes_the_contact_from_the_next_campaign_of_that_tenant_only(self):
        first, first_connection = self.tenant_with_contact("tenant_bounce_a", 4601)
        second, second_connection = self.tenant_with_contact("tenant_bounce_b", 4602)
        self.assertEqual(self.campaign(first, first_connection, "Una", "re-a-1", T0), (1, "accepted"))
        self.assertEqual(self.campaign(second, second_connection, "Una", "re-b-1", T0), (1, "accepted"))

        self.assertEqual(self.event("re-a-1", "delivered").json()["data"], {"status": "recorded"})
        self.assertEqual((self.recipient(first, "re-a-1"), self.suppressions(first)), ("delivered", []))
        self.assertEqual(self.event("re-a-1").json()["data"], {"status": "recorded"})
        self.assertEqual(self.event("re-a-1").json()["data"], {"status": "duplicate"})
        self.assertEqual(self.recipient(first, "re-a-1"), "bounced")
        self.assertEqual(self.suppressions(first), [(ADDRESS, "hard_bounce")])

        later = T0 + timedelta(minutes=5)
        self.assertEqual(self.campaign(first, first_connection, "Dos", "re-a-2", later), (0, None))
        self.assertEqual(self.suppressions(second), [])
        self.assertEqual(self.campaign(second, second_connection, "Dos", "re-b-2", later), (1, "accepted"))
        self.assertEqual(self.event("re-b-2", "complained").json()["data"], {"status": "recorded"})
        self.assertEqual(self.suppressions(second), [(ADDRESS, "complaint")])

    def test_an_event_that_overtakes_the_worker_still_suppresses(self):
        tenant, connection = self.tenant_with_contact("tenant_bounce_race", 4603)
        self.campaign(tenant, connection, "Una", "re-r-1", T0)
        with Session(self.engine) as db:
            bind_tenant_session(db, tenant.schema_name)
            db.scalar(select(CampaignRecipient)).provider_message_id = None
            db.commit()
        self.assertEqual(self.event("re-r-1").json()["data"], {"status": "recorded"})
        self.assertEqual(self.suppressions(tenant), [(ADDRESS, "hard_bounce")])

    def test_a_conversation_email_shows_its_outcome(self):
        tenant, connection = self.tenant_with_contact("tenant_bounce_conversation", 4604)
        transport = FakeOutboxTransport()
        with Session(self.engine) as db:
            for key in ("one", "two"):
                send_conversation_email(
                    db, tenant, 1, connection_id=connection, to_email=ADDRESS, subject="Hola", body_text="Texto",
                    idempotency_key=f"conversation-{key}", actor_user_id="1", now=T0,
                )
            dispatch_tenant_outbox_batch(db, tenant, settings=SETTINGS, transport=transport, limit=5, now=T0)

        def statuses():
            with Session(self.engine) as db:
                bind_tenant_session(db, tenant.schema_name)
                return list(db.scalars(select(Message.delivery_status).order_by(Message.id)))

        self.assertEqual(statuses(), ["sent", "sent"])
        self.event("msg-1", "delivered")
        self.event("msg-2")
        self.assertEqual(statuses(), ["delivered", "failed"])
        self.event("msg-1", "complained")
        self.assertEqual(statuses(), ["delivered", "failed"])
        self.assertEqual(self.suppressions(tenant), [(ADDRESS, "hard_bounce"), (ADDRESS, "complaint")])

    def test_unknown_suspended_and_foreign_callers(self):
        tenant, connection = self.tenant_with_contact("tenant_bounce_state", 4605)
        self.campaign(tenant, connection, "Una", "re-s-1", T0)
        self.assertEqual(self.event("never-sent-here").json()["data"], {"status": "unknown"})
        self.assertEqual(self.event("re-s-1", token="").status_code, 401)
        for token in ("auth-example", "agent-example"):
            self.assertEqual(self.event("re-s-1", token=token).status_code, 403)
        self.assertEqual(self.event("re-s-1", "clicked").status_code, 422)
        self.assertEqual(self.http.post("/internal/email-events", json={"event_type": "bounced", "to": ADDRESS}, headers={"X-Internal-Token": "mail-example"}).status_code, 422)

        def status(value):
            with Session(self.engine) as db:
                db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == 4605)).status = value
                db.commit()

        status("suspended")
        self.assertEqual(self.event("re-s-1").status_code, 403)
        self.assertEqual(self.suppressions(tenant), [])
        status("active")
        self.assertEqual(self.event("re-s-1").json()["data"], {"status": "recorded"})
        with Session(self.engine) as db:
            purge_tenant_schema(db, 4605)
        self.assertEqual(self.event("re-s-1", "complained").json()["data"], {"status": "unknown"})

    def test_identifiers_are_forgotten(self):
        now = datetime.now(timezone.utc)
        tenant = self.seed("tenant_bounce_retention", 4606)
        with Session(self.engine) as db:
            for name, age in (("old", 91), ("recent", 89)):
                remember_email(db, tenant, job_id=1, message_id=name, now=now - timedelta(days=age))
            remember_email(db, tenant, job_id=1, message_id=None, now=now)
            forget_old_emails(db, now)
            self.assertIsNone(db.get(EmailDelivery, "old"))
            self.assertEqual(db.scalar(select(func.count()).where(EmailDelivery.auth_tenant_id == 4606)), 1)


if __name__ == "__main__":
    unittest.main()
