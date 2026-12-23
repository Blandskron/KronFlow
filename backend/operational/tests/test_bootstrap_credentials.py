"""init writes one Redis user per service and one credential per pair of services."""

import base64
import hashlib
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parents[3] / "deploy/bootstrap/initialize.py"
SERVICES = ("postgres", "iam", "operational", "agent", "channel", "redis", "mail", "bff")


class InitCase(unittest.TestCase):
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
            for name in ("iam/redis_url", "operational/redis_url", "operational/jwt_revocation_redis_url", "agent/redis_url", "mail/redis_url", "bff/bff_redis_url")
        }


class RedisCredentialTests(InitCase):
    def test_each_service_gets_its_own_user_and_keeps_it(self):
        urls = self.run_init()
        parsed = {name: urlsplit(value) for name, value in urls.items()}
        self.assertEqual([url.username for url in parsed.values()], ["auth", "operational", "operational", "agent", "mail", "bff"])
        self.assertEqual([url.path for url in parsed.values()], ["/0", "/2", "/0", "/0", "/1", "/3"])
        acl = (self.root / "redis/users.acl").read_text(encoding="utf-8")
        self.assertIn("user default off\n", acl)
        for url in parsed.values():
            self.assertIn(f"user {url.username} on #{hashlib.sha256(url.password.encode()).hexdigest()} ", acl)
            self.assertNotIn(url.password, acl)
        self.assertEqual(self.run_init(), urls)

    def test_the_key_of_the_browser_sessions_is_kept(self):
        self.run_init()
        path = self.root / "bff/bff_session_keys"
        key = path.read_text(encoding="utf-8")
        self.assertEqual(len(base64.urlsafe_b64decode(key)), 32)
        path.chmod(0o755)
        path.write_text("another," + key, encoding="utf-8")
        self.run_init()
        self.assertEqual(path.read_text(encoding="utf-8"), "another," + key)

    def test_the_old_example_address_is_ignored_but_an_own_redis_is_kept(self):
        default = self.run_init()
        for old in ("redis://redis:6379/0", "redis://kronflow-redis:6379/0", "redis://flowkron-redis:6379/0"):
            self.assertEqual(self.run_init(REDIS_URL=old, JWT_REVOCATION_REDIS_URL=old), default)
        own = "rediss://someone:synthetic@cache.example.test:6380/3"
        urls = self.run_init(REDIS_URL=own)
        for bundled in ("mail/redis_url", "bff/bff_redis_url"):
            self.assertEqual(urls.pop(bundled), default[bundled])
        self.assertEqual(set(urls.values()), {own})


class PairCredentialTests(InitCase):
    def values(self):
        return {
            pair: ((self.root / sent).read_text(encoding="utf-8"), (self.root / accepted).read_text(encoding="utf-8").split())
            for pair, (sent, accepted, _) in self.script.PAIRS.items()
        }

    def change(self, *arguments):
        for path in self.root.rglob("*"):
            path.chmod(0o755)
        with patch.dict(os.environ, {}, clear=True), patch("builtins.print"):
            self.script.change_pair(*arguments, root=self.root)

    def assert_separate(self, values):
        self.assertEqual(len({sent for sent, _ in values.values()}), len(self.script.PAIRS))
        for pair, (sent, accepted) in values.items():
            self.assertEqual(accepted, [sent], pair)

    def test_each_pair_has_its_own_and_keeps_it(self):
        self.run_init()
        values = self.values()
        self.assert_separate(values)
        self.run_init()
        self.assertEqual(self.values(), values)

    def test_shared_credentials_are_replaced_after_an_upgrade_or_a_rollback(self):
        self.run_init()
        before = self.values()
        for path in self.root.rglob("*"):
            path.chmod(0o755)
        # What the previous version writes at every start.
        shared, bridge = before["auth", "operational"][0], before["baileys", "operational"][0]
        for name in ("operational", "agent"):
            (self.root / name / "internal_token").write_text(shared, encoding="utf-8")
        for name in ("iam", "operational", "agent"):
            (self.root / name / "baileys_internal_token").write_text(bridge, encoding="utf-8")
        self.run_init()
        after = self.values()
        self.assertEqual(len({sent for sent, _ in after.values()}), len(after))
        for pair, (sent, accepted) in after.items():
            self.assertEqual(accepted[0], sent)
            # The two that were shared stay with one pair only.
            for old, owner in ((shared, ("auth", "operational")), (bridge, ("baileys", "operational"))):
                self.assertEqual(old in accepted, pair == owner, pair)

    def test_a_rotation_accepts_both_until_the_old_one_is_retired(self):
        self.run_init()
        before = self.values()
        self.change("rotate", "agent", "operational")
        old = before["agent", "operational"][0]
        rotated = self.values()
        new, accepted = rotated.pop(("agent", "operational"))
        self.assertNotEqual(new, old)
        self.assertEqual(accepted, [new, old])
        self.assertEqual(rotated, {pair: value for pair, value in before.items() if pair != ("agent", "operational")})
        self.run_init()
        self.assertEqual(self.values()["agent", "operational"][1], [new, old])
        self.change("retire", "agent", "operational")
        self.assert_separate(self.values())
        with self.assertRaises(SystemExit):
            self.change("rotate", "mail", "agent")
