import base64
import logging

import pytest

from app import config as config_module
from app.config import (
    ClientConfig,
    ConfigurationError,
    SenderConfig,
    validate_runtime_settings,
)

from .conftest import make_settings


def test_default_test_settings_are_valid():
    validate_runtime_settings(make_settings())


def test_client_cannot_authorize_a_missing_sender():
    settings = make_settings(internal_clients_json={"x": ClientConfig(api_key="client-test-key", allowed_senders=["ghost"])})
    with pytest.raises(ConfigurationError, match="ghost"):
        validate_runtime_settings(settings)


def test_clients_cannot_share_an_api_key():
    shared = "same-test-key"
    settings = make_settings(internal_clients_json={
        "a": ClientConfig(api_key=shared, allowed_senders=["kronflow"]),
        "b": ClientConfig(api_key=shared, allowed_senders=["kronflow"]),
    })
    with pytest.raises(ConfigurationError, match="comparten"):
        validate_runtime_settings(settings)


def test_production_requires_provider_senders_clients_and_redis():
    with pytest.raises(ConfigurationError, match="REDIS_URL"):
        validate_runtime_settings(make_settings(app_env="production"))
    validate_runtime_settings(make_settings(app_env="production", redis_url="redis://redis:6379/1"))


@pytest.mark.parametrize("overrides", [
    {"resend_base_url": "http://api.resend.com"},
    {"rate_limit_requests": 0},
    {"resend_total_timeout_seconds": 0},
    {"idempotency_lock_seconds": 5},
    {"idempotency_ttl_seconds": 10},
    {"max_body_bytes": 10},
    {"resend_webhook_secret": "whsec_***not-base64***"},
    {"email_senders_json": {"kronflow": SenderConfig.model_validate({"from": "a@example.com\r\nBcc: x@example.com"})}, "internal_clients_json": {}},
])
def test_invalid_settings_fail_fast(overrides):
    with pytest.raises(ConfigurationError):
        validate_runtime_settings(make_settings(**overrides))


def test_valid_webhook_secret_is_accepted():
    secret = "whsec_" + base64.b64encode(b"x" * 32).decode()
    validate_runtime_settings(make_settings(resend_webhook_secret=secret))


def test_get_settings_never_logs_secret_values(monkeypatch, caplog):
    monkeypatch.setenv("INTERNAL_CLIENTS_JSON", '{"auth": {"api_key": "do-not-log-this-value", "allowed_senders": [], "extra": 1}}')
    config_module.get_settings.cache_clear()
    with caplog.at_level(logging.ERROR), pytest.raises(ConfigurationError):
        config_module.get_settings()
    config_module.get_settings.cache_clear()
    assert "configuration_invalid" in caplog.text
    assert "do-not-log-this-value" not in caplog.text
