import base64
import hashlib
import hmac
import json
import time

import pytest

from app.errors import StoreUnavailable
from app.main import app
from app.webhooks import RedisWebhookEventStore, verify_resend_signature

SECRET = f"whsec_{base64.b64encode(b'super-secret-signing-key-32bytes').decode()}"
URL = "/api/v1/webhooks/resend"


def _sign_svix(secret: str, svix_id: str, timestamp: str, body: bytes) -> str:
    raw_secret = base64.b64decode(secret.removeprefix("whsec_"))
    mac = hmac.new(raw_secret, f"{svix_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return f"v1,{base64.b64encode(mac).decode()}"


def _headers(body: bytes, svix_id: str = "msg_evt_1", ts: str | None = None, secret: str = SECRET) -> dict:
    ts = ts or str(int(time.time()))
    return {"svix-id": svix_id, "svix-timestamp": ts, "svix-signature": _sign_svix(secret, svix_id, ts, body)}


BODY = json.dumps({"type": "email.delivered", "data": {"email_id": "msg-1", "to": ["person@example.com"]}}).encode()


@pytest.mark.asyncio
async def test_resend_webhook_signature_and_dedup(client):
    app.state.settings.resend_webhook_secret = SECRET
    ts = str(int(time.time()))
    bad = await client.post(URL, content=BODY, headers={"svix-id": "msg_evt_1", "svix-timestamp": ts, "svix-signature": "v1,invalid"})
    assert bad.status_code == 401
    first = await client.post(URL, content=BODY, headers=_headers(BODY, ts=ts))
    assert first.status_code == 200
    assert first.json() == {"success": True, "duplicate": False}
    dup = await client.post(URL, content=BODY, headers=_headers(BODY, ts=ts))
    assert dup.json() == {"success": True, "duplicate": True}


@pytest.mark.asyncio
async def test_webhook_without_secret_is_503_so_resend_retries(client):
    app.state.settings.resend_webhook_secret = ""
    response = await client.post(URL, content=BODY, headers=_headers(BODY))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "WEBHOOK_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_webhook_rejects_replays_tampering_and_bad_ids(client):
    app.state.settings.resend_webhook_secret = SECRET
    stale = str(int(time.time()) - 301)
    assert (await client.post(URL, content=BODY, headers=_headers(BODY, ts=stale))).status_code == 401
    headers = _headers(BODY, svix_id="msg_evt_2")
    assert (await client.post(URL, content=BODY + b" ", headers=headers)).status_code == 401
    weird = "evt with spaces"
    assert (await client.post(URL, content=BODY, headers=_headers(BODY, svix_id=weird))).status_code == 401
    other_secret = f"whsec_{base64.b64encode(b'another-signing-key-of-32-bytes!').decode()}"
    assert (await client.post(URL, content=BODY, headers=_headers(BODY, svix_id="msg_evt_3", secret=other_secret))).status_code == 401


@pytest.mark.asyncio
async def test_webhook_invalid_json_is_400_and_not_marked_seen(client):
    app.state.settings.resend_webhook_secret = SECRET
    body = b"not json"
    response = await client.post(URL, content=body, headers=_headers(body, svix_id="msg_evt_json"))
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "WEBHOOK_PAYLOAD_INVALID"
    assert await app.state.webhook_store.mark_if_new("msg_evt_json") is True


@pytest.mark.asyncio
async def test_webhook_store_outage_is_503(client):
    app.state.settings.resend_webhook_secret = SECRET

    class DownStore:
        async def mark_if_new(self, event_id):
            raise StoreUnavailable()

    app.state.webhook_store = DownStore()
    response = await client.post(URL, content=BODY, headers=_headers(BODY, svix_id="msg_evt_down"))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "STORE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_webhook_logs_type_and_id_but_not_recipients(client, caplog):
    app.state.settings.resend_webhook_secret = SECRET
    with caplog.at_level("INFO", logger="test.audit"):
        await client.post(URL, content=BODY, headers=_headers(BODY, svix_id="msg_evt_log"))
    text = caplog.text
    assert "event_type=email.delivered" in text and "message_id=msg-1" in text
    assert "person@example.com" not in text


def test_signature_accepts_any_of_several_v1_signatures():
    ts = str(int(time.time()))
    good = _sign_svix(SECRET, "msg_x", ts, BODY)
    assert verify_resend_signature(BODY, SECRET, "msg_x", ts, f"v1,AAAA {good}")
    assert not verify_resend_signature(BODY, SECRET, "msg_x", ts, good.removeprefix("v1,"))
    assert not verify_resend_signature(BODY, "whsec_%%%", "msg_x", ts, good)
    assert not verify_resend_signature(BODY, SECRET, "msg_x", "not-a-number", good)


@pytest.mark.asyncio
async def test_redis_webhook_event_store_deduplicates_with_ttl():
    class FakeAsyncRedis:
        def __init__(self):
            self.keys = {}

        async def set(self, key, value, nx=False, ex=None):
            if nx and key in self.keys:
                return False
            self.keys[key] = (value, ex)
            return True

        async def aclose(self):
            return None

    fake = FakeAsyncRedis()
    store = RedisWebhookEventStore("redis://unused:6379/0", ttl_seconds=3600, redis_client=fake)
    assert await store.mark_if_new("evt-redis-1") is True
    assert await store.mark_if_new("evt-redis-1") is False
    assert fake.keys["email-gateway:webhook:evt-redis-1"] == ("1", 3600)
    await store.close()


@pytest.mark.asyncio
async def test_redis_webhook_store_maps_outages():
    from redis.exceptions import ConnectionError as RedisConnectionError

    class Broken:
        async def set(self, *args, **kwargs):
            raise RedisConnectionError("down")

    store = RedisWebhookEventStore("redis://unused", redis_client=Broken())
    with pytest.raises(StoreUnavailable):
        await store.mark_if_new("evt")
