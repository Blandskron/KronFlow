from unittest.mock import Mock
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from test_message_identity import PostgresCase

from app.services.landing_messages import execute, deliver_contact, Message
from app.core.config import Settings
from app.services.outbox_dispatcher import TransportResult


class ContactDeliveryTests(PostgresCase):
    def test_durable_single_delivery(self):
        settings = Settings(
            _env_file=None, contact_mode="product", contact_notify_to="team@example.com"
        )
        factory = sessionmaker(bind=self.engine)
        data = {
            "key": str(uuid4()),
            "form": dict(
                name="Synthetic",
                email="user@example.com",
                message="Private inquiry",
                accept_terms=True,
                privacy_notice_version="test",
            ),
        }
        for _ in range(2):
            with factory.begin() as db:
                execute(db, "submit", data, settings)
        transport = Mock()
        transport.send_email.return_value = TransportResult(200)
        settings.contact_mode = "paused"
        deliver_contact(factory, settings, transport)
        transport.send_email.assert_not_called()
        with self.assertRaises(HTTPException), factory.begin() as db:
            execute(db, "submit", dict(data, key=str(uuid4())), settings)
        settings.contact_mode = "product"
        for _ in range(2):
            deliver_contact(factory, settings, transport)
        transport.send_email.assert_called_once()
        args = transport.send_email.call_args.kwargs
        self.assertEqual(args["to"], ["team@example.com"])
        self.assertNotIn("Private inquiry", str(args))
        self.assertNotIn("user@example.com", str(args))
        with factory.begin() as db:
            row = db.scalars(select(Message)).one()
            self.assertEqual(row.delivery, "sent")
            self.assertEqual(args["idempotency_key"], "landing-" + row.submission)
            execute(db, "erase", {"email": row.email}, settings)
        with factory.begin() as db:
            execute(db, "submit", dict(data, key=str(uuid4())), settings)
        transport.send_email.return_value = TransportResult(None, error="timeout")
        for _ in range(2):
            deliver_contact(factory, settings, transport)
        self.assertEqual(transport.send_email.call_count, 2)
        with factory() as db:
            self.assertEqual(db.scalars(select(Message)).one().delivery, "uncertain")
