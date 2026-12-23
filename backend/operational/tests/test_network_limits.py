"""Client address behind the gateway, and limits shared by every replica (A-06)."""

import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core import admission
from app.core.config import Settings
from app.core.database import get_db
from app.core.network import client_address
from app.core.rate_limit import IngestRateLimiter
from app.main import app
from app.services import capture_service


def request(*forwarded, peer="172.18.0.9"):
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded]
    return Request({"type": "http", "headers": headers, "client": (peer, 1) if peer else None})


def behind(proxies):
    return patch("app.core.network.get_settings", return_value=Settings(trusted_proxy_count=proxies))


class SharedRedis:
    """The sorted sets that the limiter uses. `down` makes every call fail."""

    def __init__(self):
        self.sets, self.down = {}, False

    def pipeline(self):
        return _Pipeline(self)


class _Pipeline:
    def __init__(self, redis):
        self.redis, self.calls = redis, []

    def __getattr__(self, name):
        return lambda key, *args: self.calls.append((name, self.redis.sets.setdefault(key, {}), args))

    def execute(self):
        if self.redis.down:
            raise ConnectionError
        results = []
        for name, members, args in self.calls:
            if name == "zremrangebyscore":
                for member in [m for m, score in members.items() if score <= args[1]]:
                    del members[member]
            elif name == "zadd":
                members.update(args[0])
            results.append(len(members) if name == "zcard" else True)
        return results


class ClientAddressTests(unittest.TestCase):
    def test_the_header_is_ignored_without_a_trusted_proxy(self):
        self.assertEqual(client_address(request("203.0.113.7")), "172.18.0.9")
        self.assertEqual(client_address(request(peer=None)), "unknown")

    def test_only_the_hops_of_trusted_proxies_count(self):
        cases = (
            (1, ("203.0.113.7",), "203.0.113.7"),
            (1, ("6.6.6.6, 203.0.113.7",), "203.0.113.7"),
            (1, ("6.6.6.6", "203.0.113.7"), "203.0.113.7"),
            (2, ("6.6.6.6, 203.0.113.7, 172.18.0.2",), "203.0.113.7"),
            (1, ("2001:DB8::1",), "2001:db8::1"),
            (1, ("not-an-address",), "172.18.0.9"),
            (1, (), "172.18.0.9"),
        )
        for proxies, forwarded, expected in cases:
            with self.subTest(proxies=proxies, forwarded=forwarded), behind(proxies):
                self.assertEqual(client_address(request(*forwarded)), expected)


class IngestAdmissionTests(unittest.TestCase):
    URL = "/api/v1/ingest/whatsapp/inventory"

    def setUp(self):
        self.new_replica()
        self.addCleanup(self.new_replica)
        app.dependency_overrides[get_db] = lambda: MagicMock()
        self.addCleanup(app.dependency_overrides.clear)
        self.redis = SharedRedis()
        self.limiter = IngestRateLimiter("redis://unused", redis_client=self.redis)
        for change in (patch("app.core.rate_limit.get_limiter", lambda _: self.limiter), patch.object(admission, "ORIGIN_LIMIT", 5), behind(1)):
            change.start()
            self.addCleanup(change.stop)
        self.client = TestClient(app)

    @staticmethod
    def new_replica():
        """Another process shares Redis but none of this memory."""
        admission._origins.clear()
        admission._global.clear()

    def burst(self, count, forwarded):
        return [self.client.get(self.URL, headers={"X-Forwarded-For": forwarded}).status_code for _ in range(count)]

    def test_each_client_has_its_own_quota_and_a_forged_header_does_not_change_it(self):
        self.assertEqual(self.burst(6, "203.0.113.7"), [401] * 5 + [429])
        self.assertEqual(self.burst(1, "6.6.6.6, 203.0.113.7"), [429])
        self.assertEqual(self.burst(1, "203.0.113.8"), [401])

    def test_two_replicas_share_the_quota(self):
        self.assertEqual(self.burst(3, "203.0.113.7"), [401] * 3)
        self.new_replica()
        self.assertEqual(self.burst(3, "203.0.113.7"), [401, 401, 429])

    def test_without_redis_each_replica_keeps_its_own_limit_and_no_address_is_logged(self):
        self.redis.down = True
        with self.assertLogs("operational.rate_limit", "WARNING") as logs:
            self.assertEqual(self.burst(6, "203.0.113.7"), [401] * 5 + [429])
        self.assertNotIn("203.0.113.7", "".join(logs.output))


class RedisPauseTests(unittest.TestCase):
    def test_a_slow_failure_still_pauses_and_one_request_finds_redis_again(self):
        redis, attempts = SharedRedis(), []
        pipeline = redis.pipeline
        redis.pipeline = lambda: attempts.append(1) or pipeline()
        redis.down = True
        limiter = IngestRateLimiter("redis://unused", redis_client=redis)
        started = time.time()
        # The attempt took 8 seconds: more than the pause.
        limiter.allow("a", 5, now=started - 8)
        limiter.allow("a", 5, now=started)
        self.assertEqual(len(attempts), 1)
        # After the pause a single request tries, and success ends it.
        limiter.allow("a", 5, now=started + 6)
        limiter.allow("a", 5, now=started)
        self.assertEqual(len(attempts), 2)
        redis.down = False
        limiter.allow("a", 5, now=started + 12)
        self.assertEqual(limiter._redis_failed_until, 0.0)


class CredentialLimitTests(unittest.TestCase):
    def test_the_limit_belongs_to_the_credential(self):
        runtime = SimpleNamespace(auth_tenant_id=1, tenant_slug="a", schema_name="tenant_a", tenant_code="a", plan="free", status="active")
        limiter = IngestRateLimiter("")

        def use(credential_id):
            credential = SimpleNamespace(id=credential_id, key_hash="x", revoked_at=None, expires_at=None, scopes=["leads:create"], auth_tenant_id=1)
            db = MagicMock()
            db.scalar.side_effect = [credential, runtime]
            return capture_service.authenticate_scoped_credential(db, "prefix.secret", required_scope="leads:create")

        with patch.object(capture_service, "verify_secret", return_value=True), \
             patch.object(capture_service, "get_limiter", return_value=limiter), \
             patch.object(capture_service, "get_settings", return_value=Settings(credential_rate_limit_per_minute=2)):
            use(1), use(1)
            with self.assertRaises(HTTPException) as refused:
                use(1)
            self.assertEqual((refused.exception.status_code, refused.exception.headers), (429, {"Retry-After": "60"}))
            use(2)


if __name__ == "__main__":
    unittest.main()
