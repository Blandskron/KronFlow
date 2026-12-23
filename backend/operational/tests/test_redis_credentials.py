"""init writes one Redis user per service and never falls back to the old address without a password."""

import hashlib
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parents[3] / "deploy/bootstrap/initialize.py"
SERVICES = ("postgres", "iam", "operational", "agent", "channel", "redis", "mail")


class RedisCredentialTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("kronflow_initialize", SCRIPT)
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for name in SERVICES:
            (self.root / name).mkdir()

    def run_init(self, **environment):
        for path in self.root.rglob("*"):
            path.chmod(0o755)  # Windows cannot replace a read-only file
        with patch.dict(os.environ, environment, clear=True):
            self.script.initialize(self.root)
        return {
            name: (self.root / name).read_text(encoding="utf-8")
            for name in ("iam/redis_url", "operational/redis_url", "operational/jwt_revocation_redis_url", "agent/redis_url", "mail/redis_url")
        }

    def test_each_service_gets_its_own_user_and_keeps_it(self):
        urls = self.run_init()
        parsed = {name: urlsplit(value) for name, value in urls.items()}
        self.assertEqual([url.username for url in parsed.values()], ["auth", "operational", "operational", "agent", "mail"])
        self.assertEqual([url.path for url in parsed.values()], ["/0", "/2", "/0", "/0", "/1"])
        acl = (self.root / "redis/users.acl").read_text(encoding="utf-8")
        self.assertIn("user default off\n", acl)
        for url in parsed.values():
            self.assertIn(f"user {url.username} on #{hashlib.sha256(url.password.encode()).hexdigest()} ", acl)
            self.assertNotIn(url.password, acl)
        self.assertEqual(self.run_init(), urls)

    def test_the_old_example_address_is_ignored_but_an_own_redis_is_kept(self):
        default = self.run_init()
        for old in ("redis://redis:6379/0", "redis://kronflow-redis:6379/0", "redis://flowkron-redis:6379/0"):
            self.assertEqual(self.run_init(REDIS_URL=old, JWT_REVOCATION_REDIS_URL=old), default)
        own = "rediss://someone:synthetic@cache.example.test:6380/3"
        urls = self.run_init(REDIS_URL=own)
        self.assertEqual(urls.pop("mail/redis_url"), default["mail/redis_url"])
        self.assertEqual(set(urls.values()), {own})
