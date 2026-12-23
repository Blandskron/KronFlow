"""MAIL-20: Operational confirms a bounce or a complaint before the provider is told that it arrived."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio

from app.config import ConfigurationError, validate_runtime_settings
from app.main import app
from tests.conftest import make_settings
from tests.test_webhooks import SECRET, URL, _headers


class Operational:
    def __init__(self):
        self.answer, self.received = httpx.Response(200, json={"data": {"status": "recorded"}}), []

    def __call__(self, request):
        self.received.append((str(request.url), request.headers["x-internal-token"], json.loads(request.content)))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest_asyncio.fixture
async def operational(client):
    app.state.settings = make_settings(
        resend_webhook_secret=SECRET, operational_service_url="http://operational:8001", operational_internal_token="pair-test-token"
    )
    fake = Operational()
    app.state.operational = httpx.AsyncClient(
        base_url="http://operational:8001", transport=httpx.MockTransport(fake), headers={"X-Internal-Token": "pair-test-token"}
    )
    yield fake
    await app.state.operational.aclose()


def event(kind, *, age=3600, event_id="evt-1", **data):
    created = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat()
    body = {"type": kind, "created_at": "2026-11-22T23:41:12.126Z", "data": {"email_id": "msg-1", "created_at": created, "to": ["person@example.com"], **data}}
    raw = json.dumps(body).encode()
    return {"content": raw, "headers": _headers(raw, svix_id=event_id)}


@pytest.mark.asyncio
async def test_only_final_outcomes_are_forwarded_and_never_the_address(client, operational):
    for index, (kind, data, wanted) in enumerate((
        ("email.bounced", {"bounce": {"type": "Permanent"}}, "bounced"),
        ("email.complained", {}, "complained"),
        ("email.suppressed", {}, "bounced"),
        ("email.delivered", {}, "delivered"),
        ("email.bounced", {"bounce": {"type": "Transient"}}, None),
        ("email.bounced", {"bounce": {"type": "Undetermined"}}, None),
        ("email.bounced", {}, None),
        ("email.delivery_delayed", {}, None),
        ("email.complained", {"email_id": None}, None),
    )):
        operational.received.clear()
        response = await client.post(URL, **event(kind, event_id=f"evt-{index}", **data))
        assert response.json() == {"success": True, "duplicate": False}
        if wanted is None:
            assert operational.received == []
            continue
        ((url, token, sent),) = operational.received
        assert (url, token) == ("http://operational:8001/internal/email-events", "pair-test-token")
        assert sent == {
            "event_id": f"evt-{index}", "event_type": wanted, "message_id": "msg-1", "occurred_at": "2026-11-22T23:41:12.126000+00:00",
        }


@pytest.mark.asyncio
async def test_an_event_is_not_lost_while_operational_is_down(client, operational, caplog):
    message = event("email.complained")
    for answer in (httpx.ConnectError("down person@example.com"), httpx.Response(500), httpx.Response(403), httpx.Response(200, text="?"), httpx.Response(200, json=[])):
        operational.answer = answer
        response = await client.post(URL, **message)
        assert (response.status_code, response.json()["detail"]["code"]) == (503, "EVENT_NOT_DELIVERED")
    assert "person@example.com" not in caplog.text
    operational.answer = httpx.Response(200, json={"data": {"status": "recorded"}})
    assert (await client.post(URL, **message)).json()["duplicate"] is False
    assert (await client.post(URL, **message)).json()["duplicate"] is True


@pytest.mark.asyncio
async def test_an_unknown_email_is_accepted_unless_it_was_just_sent(client, operational):
    operational.answer = httpx.Response(200, json={"data": {"status": "unknown"}})
    assert (await client.post(URL, **event("email.complained", age=1))).status_code == 503
    assert (await client.post(URL, **event("email.delivered", age=1, event_id="evt-2"))).status_code == 200
    assert (await client.post(URL, **event("email.complained"))).status_code == 200


@pytest.mark.asyncio
async def test_a_bad_signature_never_reaches_operational_and_the_delivery_can_be_turned_off(client, operational):
    message = event("email.complained")
    forged = {**message, "headers": {**message["headers"], "svix-signature": "v1,AAAA"}}
    assert (await client.post(URL, **forged)).status_code == 401
    app.state.settings.operational_service_url = ""
    assert (await client.post(URL, **message)).status_code == 200
    assert operational.received == []


def test_the_address_needs_its_credential():
    with pytest.raises(ConfigurationError):
        validate_runtime_settings(make_settings(operational_service_url="http://operational:8001"))
