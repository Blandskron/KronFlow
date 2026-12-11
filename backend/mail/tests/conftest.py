import logging

import httpx
import pytest_asyncio

from app.config import ClientConfig, SenderConfig, Settings
from app.email import EmailResult
from app.idempotency import MemoryIdempotencyStore
from app.main import app
from app.rate_limit import RateLimiter
from app.service import EmailService
from app.webhooks import MemoryWebhookEventStore

AUTH = {"Authorization": "Bearer internal-test-key"}
OPS_AUTH = {"Authorization": "Bearer operational-test-key"}


class FakeProvider:
    """Records messages; ``fail_with`` makes the next sends raise."""

    def __init__(self):
        self.calls = 0
        self.messages = []
        self.fail_with: Exception | None = None

    async def send(self, message):
        self.calls += 1
        self.messages.append(message)
        if self.fail_with is not None:
            raise self.fail_with
        return EmailResult(True, "resend", f"msg-{self.calls}", "accepted")


def make_settings(**overrides) -> Settings:
    values = {
        "resend_api_key": "test-key",
        "redis_url": "",
        "email_senders_json": {
            "blandskron": SenderConfig.model_validate({"from": "Blandskron <no-reply@example.com>", "reply_to": "reply@example.com"}),
            "kronflow": SenderConfig.model_validate({"from": "KronFlow <no-reply@example.com>"}),
            "locked": SenderConfig.model_validate({"from": "Locked <no-reply@example.com>", "reply_to": "fixed@example.com", "lock_reply_to": True}),
        },
        "internal_clients_json": {
            "kronflow": ClientConfig(api_key="internal-test-key", allowed_senders=["blandskron", "kronflow", "locked"]),
            "operational": ClientConfig(api_key="operational-test-key", allowed_senders=["kronflow"]),
        },
        "rate_limit_requests": 100,
        "rate_limit_window_seconds": 60,
        "enable_legacy_mail_endpoint": False,
    }
    values.update(overrides)
    return Settings(**values)


def install_state(settings: Settings, provider, store=None):
    store = store or MemoryIdempotencyStore()
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds)
    app.state.audit_logger = logging.getLogger("test.audit")
    app.state.webhook_store = MemoryWebhookEventStore()
    app.state.idempotency = store
    app.state.email_service = EmailService(settings, provider, store)
    app.state.fake_provider = provider
    return store


@pytest_asyncio.fixture
async def client():
    install_state(make_settings(), FakeProvider())
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def send_payload(**overrides):
    payload = {
        "sender_key": "blandskron",
        "to": ["person@example.com"],
        "subject": "Test",
        "text": "Body",
        "idempotency_key": "example-key-1",
    }
    payload.update(overrides)
    return {key: value for key, value in payload.items() if value is not None}
