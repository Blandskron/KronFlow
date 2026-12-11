import asyncio
import json

import pytest

from app.errors import ProviderError
from app.main import app
from app.models import EmailSendRequest
from app.rate_limit import RateLimiter

from .conftest import AUTH, OPS_AUTH, send_payload

SEND = "/api/v1/emails/send"


@pytest.mark.asyncio
async def test_health_and_ready(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    ready = await client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "provider": "resend", "senders_configured": 3}


@pytest.mark.asyncio
async def test_ready_is_503_without_provider_or_store(client):
    app.state.settings.resend_api_key = ""
    assert (await client.get("/ready")).json()["detail"]["code"] == "NOT_READY"
    app.state.settings.resend_api_key = "test-key"

    class DownStore:
        async def ping(self):
            return False

    healthy = app.state.idempotency
    app.state.idempotency = DownStore()
    response = await client.get("/ready")
    app.state.idempotency = healthy
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "STORE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_requires_bearer(client):
    response = await client.post(SEND, json={})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "AUTH_REQUIRED"
    assert response.headers["www-authenticate"] == "Bearer"
    basic = await client.post(SEND, headers={"Authorization": "Basic abc"}, json={})
    assert basic.status_code == 401


@pytest.mark.asyncio
async def test_unknown_client_and_sender_are_rejected(client):
    unknown = await client.post(SEND, headers={"Authorization": "Bearer wrong"}, json={})
    assert unknown.status_code == 401
    assert unknown.json()["detail"]["code"] == "AUTH_INVALID"
    forbidden = await client.post(SEND, headers=AUTH, json=send_payload(sender_key="unknown"))
    assert forbidden.status_code == 403
    # A valid client cannot use another client's sender.
    other = await client.post(SEND, headers=OPS_AUTH, json=send_payload(sender_key="blandskron"))
    assert other.status_code == 403
    assert other.json()["detail"]["code"] == "SENDER_FORBIDDEN"


@pytest.mark.asyncio
async def test_non_ascii_token_is_401_not_500(client):
    response = await client.post(SEND, headers={"Authorization": "Bearer clave-ñ".encode("latin-1")}, json={})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_inactive_client_is_rejected(client):
    app.state.settings.clients["operational"].active = False
    response = await client.post(SEND, headers=OPS_AUTH, json=send_payload(sender_key="kronflow"))
    app.state.settings.clients["operational"].active = True
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_valid_send_and_response(client):
    response = await client.post(SEND, headers=AUTH, json=send_payload(html="<p>Body</p>"))
    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "status": "accepted",
        "message_id": "msg-1",
        "recipients": 1,
        "provider": "resend",
        "duplicate": False,
    }
    message = app.state.fake_provider.messages[0]
    assert message.sender == "Blandskron <no-reply@example.com>"
    assert message.reply_to == "reply@example.com"
    # Resend receives a key scoped to the authenticated client.
    assert message.idempotency_key == "kronflow:example-key-1"


@pytest.mark.asyncio
async def test_recipients_are_deduplicated_case_insensitively(client):
    response = await client.post(SEND, headers=AUTH, json=send_payload(to=["a@example.com", "A@example.com", "b@example.com"]))
    assert response.json()["recipients"] == 2
    assert app.state.fake_provider.messages[0].recipients == ["a@example.com", "b@example.com"]


@pytest.mark.asyncio
async def test_idempotency_returns_stored_result(client):
    first = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="example2"))
    second = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="example2"))
    assert first.json()["message_id"] == second.json()["message_id"]
    assert first.json()["duplicate"] is False
    assert second.json()["duplicate"] is True
    assert app.state.fake_provider.calls == 1


@pytest.mark.asyncio
async def test_idempotency_is_scoped_per_client(client):
    await client.post(SEND, headers=AUTH, json=send_payload(sender_key="kronflow", idempotency_key="shared-key"))
    other = await client.post(SEND, headers=OPS_AUTH, json=send_payload(sender_key="kronflow", idempotency_key="shared-key"))
    assert other.json()["duplicate"] is False
    assert app.state.fake_provider.calls == 2


@pytest.mark.asyncio
async def test_reused_key_with_other_content_is_rejected(client):
    await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="reuse-key"))
    reused = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="reuse-key", subject="Otro"))
    assert reused.status_code == 422
    assert reused.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert app.state.fake_provider.calls == 1


@pytest.mark.asyncio
async def test_failed_send_releases_key_so_a_retry_can_succeed(client):
    provider = app.state.fake_provider
    provider.fail_with = ProviderError("PROVIDER_UNAVAILABLE")
    failed = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="retry-key"))
    assert failed.status_code == 502
    assert failed.json()["detail"]["code"] == "PROVIDER_UNAVAILABLE"
    provider.fail_with = None
    retried = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="retry-key"))
    assert retried.status_code == 200
    assert retried.json()["duplicate"] is False
    # Both attempts reached Resend with the same key, which Resend deduplicates too.
    assert [m.idempotency_key for m in provider.messages] == ["kronflow:retry-key"] * 2


@pytest.mark.asyncio
async def test_provider_rejection_and_auth_failure_status_codes(client):
    provider = app.state.fake_provider
    provider.fail_with = ProviderError("PROVIDER_REQUEST_REJECTED", status_code=422, provider_status=422, retryable=False)
    rejected = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="rejected-1"))
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "PROVIDER_REQUEST_REJECTED"
    provider.fail_with = ProviderError("PROVIDER_AUTH_FAILED", status_code=503, provider_status=401)
    misconfigured = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="rejected-2"))
    assert misconfigured.status_code == 503


@pytest.mark.asyncio
async def test_concurrent_duplicate_waits_then_replays(client):
    provider = app.state.fake_provider
    release = asyncio.Event()
    original_send = provider.send

    async def slow_send(message):
        await release.wait()
        return await original_send(message)

    provider.send = slow_send
    first = asyncio.create_task(client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="concurrent")))
    await asyncio.sleep(0.05)
    second = asyncio.create_task(client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="concurrent")))
    await asyncio.sleep(0.1)
    release.set()
    first_response, second_response = await asyncio.gather(first, second)
    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json()["duplicate"] is True
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_duplicate_still_in_flight_answers_409_with_retry_after(client):
    provider = app.state.fake_provider
    hold = asyncio.Event()

    async def stuck(message):
        await hold.wait()

    provider.send = stuck
    first = asyncio.create_task(client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="stuck-key")))
    await asyncio.sleep(0.05)
    second = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="stuck-key"))
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "IDEMPOTENCY_IN_PROGRESS"
    assert second.headers["retry-after"] == "2"
    first.cancel()


@pytest.mark.asyncio
async def test_reply_to_default_override_and_lock(client):
    provider = app.state.fake_provider
    # Sender without reply_to: the request value is used (operational sends the tenant address).
    ok = await client.post(SEND, headers=AUTH, json=send_payload(sender_key="kronflow", reply_to="tenant@example.com", idempotency_key="reply-key-1"))
    assert ok.status_code == 200
    assert provider.messages[-1].reply_to == "tenant@example.com"
    # Sender with a default reply_to that is not locked: the request overrides it.
    override = await client.post(SEND, headers=AUTH, json=send_payload(reply_to="tenant@example.com", idempotency_key="reply-key-2"))
    assert override.status_code == 200
    assert provider.messages[-1].reply_to == "tenant@example.com"
    # Locked sender: a different reply_to is refused, the same one is accepted.
    locked = await client.post(SEND, headers=AUTH, json=send_payload(sender_key="locked", reply_to="tenant@example.com", idempotency_key="reply-key-3"))
    assert locked.status_code == 422
    assert locked.json()["detail"]["code"] == "REPLY_TO_FORBIDDEN"
    same = await client.post(SEND, headers=AUTH, json=send_payload(sender_key="locked", reply_to="FIXED@example.com", idempotency_key="reply-key-4"))
    assert same.status_code == 200


@pytest.mark.asyncio
async def test_strict_payload_and_content_validation(client):
    extra = await client.post(SEND, headers=AUTH, json=send_payload(**{"from": "bad@example.com"}))
    assert extra.status_code == 422
    missing_content = await client.post(SEND, headers=AUTH, json=send_payload(text=None))
    assert missing_content.status_code == 422
    for bad in (
        send_payload(subject="Hola\r\nBcc: x@example.com"),
        send_payload(subject="tab\tinside"),
        send_payload(to=[]),
        send_payload(to=[f"p{i}@example.com" for i in range(21)]),
        send_payload(to=["not-an-email"]),
        send_payload(idempotency_key="short"),
        send_payload(idempotency_key="has spaces in key"),
        send_payload(sender_key="Upper"),
        send_payload(subject="x" * 241),
    ):
        response = await client.post(SEND, headers=AUTH, json=bad)
        assert response.status_code == 422, bad
    assert app.state.fake_provider.calls == 0


@pytest.mark.asyncio
async def test_validation_errors_do_not_echo_submitted_values(client):
    response = await client.post(SEND, headers=AUTH, json=send_payload(to=["secret-person@example"], text="private body"))
    body = response.json()
    assert response.status_code == 422
    assert body["detail"]["code"] == "VALIDATION_ERROR"
    assert body["detail"]["errors"][0]["loc"] == ["body", "to", 0]
    assert "secret-person" not in response.text
    assert "private body" not in response.text


@pytest.mark.asyncio
async def test_invalid_json_is_422_envelope(client):
    response = await client.post(SEND, headers={**AUTH, "Content-Type": "application/json"}, content=b"{not json")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_oversized_bodies_are_413(client):
    app.state.settings.max_body_bytes = 2048
    declared = await client.post(SEND, headers=AUTH, json=send_payload(text="x" * 4096))
    assert declared.status_code == 413
    assert declared.json()["detail"]["code"] == "PAYLOAD_TOO_LARGE"
    assert "x-request-id" in declared.headers

    async def chunks():
        body = json.dumps(send_payload(text="y" * 4096)).encode()
        for start in range(0, len(body), 512):
            yield body[start:start + 512]

    streamed = await client.post(SEND, headers={**AUTH, "Content-Type": "application/json"}, content=chunks())
    assert streamed.status_code == 413

    async def small():
        yield json.dumps(send_payload(idempotency_key="chunked-ok")).encode()

    accepted = await client.post(SEND, headers={**AUTH, "Content-Type": "application/json"}, content=small())
    assert accepted.status_code == 200
    app.state.settings.max_body_bytes = 1_048_576


@pytest.mark.asyncio
async def test_rate_limit_is_per_client_and_ignores_forwarded_ips(client):
    app.state.rate_limiter = RateLimiter(2, 60)
    for index in range(2):
        ok = await client.post(SEND, headers={**AUTH, "X-Forwarded-For": f"10.0.0.{index}"}, json=send_payload(idempotency_key=f"rate-{index}-key"))
        assert ok.status_code == 200
    limited = await client.post(SEND, headers={**AUTH, "X-Forwarded-For": "10.9.9.9"}, json=send_payload(idempotency_key="rate-3-key"))
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "RATE_LIMITED"
    assert int(limited.headers["retry-after"]) >= 1
    # Another client keeps its own window.
    other = await client.post(SEND, headers=OPS_AUTH, json=send_payload(sender_key="kronflow", idempotency_key="rate-ops-key"))
    assert other.status_code == 200


@pytest.mark.asyncio
async def test_request_and_correlation_ids_are_validated(client):
    echoed = await client.get("/health", headers={"X-Request-ID": "req-123", "X-Correlation-ID": "corr:456"})
    assert echoed.headers["x-request-id"] == "req-123"
    assert echoed.headers["x-correlation-id"] == "corr:456"
    forged = await client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert forged.headers["x-request-id"] != "bad id with spaces"
    assert forged.headers["x-correlation-id"] == forged.headers["x-request-id"]


@pytest.mark.asyncio
async def test_unexpected_errors_use_the_standard_envelope(client):
    app.state.fake_provider.fail_with = RuntimeError("boom with secret detail")
    response = await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="boom-key"))
    assert response.status_code == 500
    assert response.json() == {"detail": {"code": "INTERNAL_ERROR", "message": "Error interno del servicio de correo."}}
    # The key was released: the same request can be retried.
    app.state.fake_provider.fail_with = None
    assert (await client.post(SEND, headers=AUTH, json=send_payload(idempotency_key="boom-key"))).status_code == 200


@pytest.mark.asyncio
async def test_legacy_endpoint_is_disabled_by_default(client):
    response = await client.post("/mail", headers=AUTH, json={
        "senderKey": "blandskron", "to": ["person@example.com"], "subject": "Test",
        "text": "Body", "idempotencyKey": "legacy-123",
    })
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "LEGACY_DISABLED"


@pytest.mark.asyncio
async def test_legacy_endpoint_accepts_only_safe_transitional_shape(client):
    app.state.settings.enable_legacy_mail_endpoint = True
    response = await client.post("/mail", headers=AUTH, json={
        "senderKey": "blandskron", "to": "person@example.com", "subject": "Legacy",
        "text": "Body", "replyTo": "", "idempotencyKey": "legacy-456",
    })
    smtp = await client.post("/mail", headers=AUTH, json={
        "senderKey": "blandskron", "to": "person@example.com", "subject": "Legacy",
        "text": "Body", "idempotencyKey": "legacy-789", "host": "smtp.example.com", "password": "x",
    })
    app.state.settings.enable_legacy_mail_endpoint = False
    assert response.status_code == 200
    assert response.json()["recipients"] == 1
    assert smtp.status_code == 422


def test_openapi_documents_security_and_errors():
    schema = app.openapi()
    send = schema["paths"]["/api/v1/emails/send"]["post"]
    assert send["security"] == [{"bearerAuth": []}]
    assert {"401", "403", "409", "413", "422", "429", "502", "503"} <= set(send["responses"])
    assert "security" not in schema["paths"]["/api/v1/webhooks/resend"]["post"]
    assert schema["paths"]["/mail"]["post"]["deprecated"] is True
    assert set(schema["paths"]) == {"/health", "/ready", "/api/v1/emails/send", "/api/v1/webhooks/resend", "/mail"}


def test_consumer_contracts_are_accepted_by_the_request_model():
    """Payloads exactly as auth (EmailGatewayBackend) and operational (StdlibOutboxTransport) build them."""
    auth_payload = {
        "sender_key": "kronflow",
        "to": ["person@example.com"],
        "subject": "Verifica tu correo",
        "idempotency_key": "kronflow-1b4e28ba-2fa1-11d2-883f-0016d3cca427",
        "text": "Verify",
        "html": "<p>Verify</p>",
    }
    operational_payload = {
        "sender_key": "kronflow",
        "to": ["lead@example.com"],
        "subject": "Campaña",
        "text": "Hola",
        "idempotency_key": "outbox:42:0123456789abcdef0123456789abcdef",
        "reply_to": "ventas@tenant.example.com",
    }
    for payload in (auth_payload, operational_payload):
        EmailSendRequest.model_validate(payload)
