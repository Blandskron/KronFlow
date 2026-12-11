import json

import httpx
import pytest

from app.email import EmailMessage
from app.errors import ProviderError
from app.resend_provider import ResendEmailProvider

from .conftest import make_settings

MESSAGE = EmailMessage(
    sender="KronFlow <no-reply@example.com>",
    recipients=["person@example.com"],
    subject="Hola",
    html=None,
    text="Cuerpo",
    reply_to="tenant@example.com",
    idempotency_key="kronflow:key-12345",
)


def provider_with(handler, **settings):
    client = httpx.AsyncClient(base_url="https://api.resend.test", transport=httpx.MockTransport(handler))
    return ResendEmailProvider(make_settings(**settings), client)


@pytest.mark.asyncio
async def test_success_sends_expected_request():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json={"id": "re_123"})

    result = await provider_with(handler).send(MESSAGE)
    assert result.success and result.message_id == "re_123"
    request = seen[0]
    assert request.url.path == "/emails"
    assert request.headers["authorization"] == "Bearer test-key"
    assert request.headers["idempotency-key"] == "kronflow:key-12345"
    # html=None is omitted, reply_to is forwarded.
    assert json.loads(request.content) == {
        "from": "KronFlow <no-reply@example.com>",
        "to": ["person@example.com"],
        "subject": "Hola",
        "text": "Cuerpo",
        "reply_to": "tenant@example.com",
    }


@pytest.mark.asyncio
async def test_accepted_with_unexpected_body_is_not_an_error():
    result = await provider_with(lambda request: httpx.Response(200, content=b"<html>")).send(MESSAGE)
    assert result.success and result.message_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 422])
async def test_validation_rejection_is_definitive_and_not_retried(status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"message": "invalid"})

    with pytest.raises(ProviderError) as exc:
        await provider_with(handler).send(MESSAGE)
    assert exc.value.code == "PROVIDER_REQUEST_REJECTED"
    assert exc.value.status_code == 422 and exc.value.retryable is False
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failure_is_a_retryable_configuration_error(status):
    with pytest.raises(ProviderError) as exc:
        await provider_with(lambda request: httpx.Response(status)).send(MESSAGE)
    assert exc.value.code == "PROVIDER_AUTH_FAILED"
    assert exc.value.status_code == 503 and exc.value.provider_status == status


@pytest.mark.asyncio
async def test_resend_idempotency_conflict_is_409():
    with pytest.raises(ProviderError) as exc:
        await provider_with(lambda request: httpx.Response(409)).send(MESSAGE)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_transient_errors_are_retried_then_succeed():
    responses = iter([httpx.Response(503), httpx.Response(429, headers={"retry-after": "0"}), httpx.Response(200, json={"id": "re_ok"})])
    result = await provider_with(lambda request: next(responses)).send(MESSAGE)
    assert result.message_id == "re_ok"


@pytest.mark.asyncio
async def test_network_errors_exhaust_attempts():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(ProviderError) as exc:
        await provider_with(handler).send(MESSAGE)
    assert exc.value.code == "PROVIDER_UNAVAILABLE" and exc.value.status_code == 502
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_long_retry_after_is_not_awaited_past_the_deadline():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"retry-after": "60"})

    with pytest.raises(ProviderError) as exc:
        await provider_with(handler, resend_total_timeout_seconds=1).send(MESSAGE)
    assert exc.value.provider_status == 429
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_per_attempt_timeout_is_capped_by_the_total_budget():
    timeouts = []

    def handler(request):
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"id": "re_1"})

    await provider_with(handler, resend_timeout_seconds=30, resend_total_timeout_seconds=2).send(MESSAGE)
    assert 0 < timeouts[0] <= 2


@pytest.mark.asyncio
async def test_missing_api_key_never_calls_resend():
    with pytest.raises(ProviderError) as exc:
        await provider_with(lambda request: pytest.fail("called"), resend_api_key="").send(MESSAGE)
    assert exc.value.code == "PROVIDER_NOT_CONFIGURED" and exc.value.status_code == 503
