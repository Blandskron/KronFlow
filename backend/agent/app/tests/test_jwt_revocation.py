"""PRV-007 / QG-2: Fast JWT revocation via shared Redis in the agent service."""

from app.core.config import Settings
from app.core.security import REVOCATION_KEY_PREFIX, is_jwt_revoked


class _FakeRedis:
    def __init__(self, store: dict[str, str] | None = None, *, fail: bool = False):
        self.store = dict(store or {})
        self.fail = fail

    def mget(self, keys: list[str]) -> list[str | None]:
        if self.fail:
            raise ConnectionError("synthetic redis outage")
        return [self.store.get(k) for k in keys]


def test_pilot_denies_unverifiable_revocation():
    settings = Settings(_env_file=None, redis_url="", jwt_revocation_required=True)
    claims = {"user_id": "12", "iat": 2000}
    assert is_jwt_revoked(claims, settings)
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis(fail=True))
    assert not is_jwt_revoked(claims, settings, redis_client=_FakeRedis())


def test_agent_core_jwt_revocation_checks_jti_session_user_tenant_and_fallback():
    settings = Settings(_env_file=None, redis_url="")
    claims = {"jti": "ag-jti-1", "session_id": "88", "user_id": "12", "tenant_id": "5", "iat": 2000}

    assert not is_jwt_revoked(claims, settings, redis_client=_FakeRedis({}))
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{REVOCATION_KEY_PREFIX}jti:ag-jti-1": "1"}))
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{REVOCATION_KEY_PREFIX}session:88": "1"}))
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{REVOCATION_KEY_PREFIX}user:12": "2000"}))
    assert not is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{REVOCATION_KEY_PREFIX}user:12": "1999"}))
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{REVOCATION_KEY_PREFIX}tenant:5": "2010"}))
    assert not is_jwt_revoked(claims, settings, redis_client=_FakeRedis(fail=True))


def test_agent_core_honours_pre_rename_revocation_markers():
    from app.core.security import LEGACY_REVOCATION_KEY_PREFIX

    settings = Settings(_env_file=None, redis_url="")
    claims = {"jti": "ag-jti-2", "user_id": "12", "iat": 2000}
    assert LEGACY_REVOCATION_KEY_PREFIX == "flowkron:jwt_revoked:"
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{LEGACY_REVOCATION_KEY_PREFIX}jti:ag-jti-2": "1"}))
    assert is_jwt_revoked(claims, settings, redis_client=_FakeRedis({f"{LEGACY_REVOCATION_KEY_PREFIX}user:12": "2000"}))


def test_agent_core_accepts_current_then_legacy_issuer_and_audience():
    from app.core.security import accepted_claim_values

    settings = Settings(_env_file=None)
    assert settings.jwt_issuer == "kronflow-auth"
    assert settings.jwt_audience == "kronflow"
    assert accepted_claim_values(settings.jwt_issuer, settings.jwt_legacy_issuers) == ["kronflow-auth", "flowkron-auth-service"]
    assert accepted_claim_values(settings.jwt_audience, settings.jwt_legacy_audiences) == ["kronflow", "flowkron"]
    # Disabling the transition window leaves only the current values.
    assert accepted_claim_values("kronflow-auth", []) == ["kronflow-auth"]
    assert accepted_claim_values("kronflow-auth", ["kronflow-auth", ""]) == ["kronflow-auth"]


def test_redis_client_library_is_a_runtime_dependency():
    # Without it security.redis is None and every revocation check silently passes (PRV-007).
    from pathlib import Path

    from app.core import security

    assert security.redis is not None
    requirements = (Path(__file__).resolve().parents[2] / "requirements.txt").read_text(encoding="utf-8")
    assert any(line.startswith("redis") for line in requirements.splitlines())
