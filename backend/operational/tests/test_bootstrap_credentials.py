"""init writes one Redis user per service and one credential per pair of services."""

import base64
import hashlib
import importlib.util
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

SCRIPT = Path(__file__).resolve().parents[3] / "deploy/bootstrap/initialize.py"
SERVICES = (
    "postgres", "operational", "agent", "channel", "redis", "mail", "bff",
    "kroniam", "kroniam-postgres", "kroniam-clients",
)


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
            for name in ("operational/redis_url", "mail/redis_url", "bff/bff_redis_url")
        }


class RedisCredentialTests(InitCase):
    def test_each_service_gets_its_own_user_and_keeps_it(self):
        urls = self.run_init()
        parsed = {name: urlsplit(value) for name, value in urls.items()}
        self.assertEqual([url.username for url in parsed.values()], ["operational", "mail", "bff"])
        self.assertEqual([url.path for url in parsed.values()], ["/2", "/1", "/3"])
        acl = (self.root / "redis/users.acl").read_text(encoding="utf-8")
        self.assertIn("user default off\n", acl)
        for url in parsed.values():
            self.assertIn(f"user {url.username} on #{hashlib.sha256(url.password.encode()).hexdigest()} ", acl)
            self.assertNotIn(url.password, acl)
        self.assertEqual(self.run_init(), urls)

    def test_what_auth_needed_disappears(self):
        self.run_init()
        for path in self.script.RETIRED_REDIS:
            (self.root / path).write_text("redis://previous", encoding="utf-8")
        self.run_init()
        self.assertFalse([path for path in self.script.RETIRED_REDIS if (self.root / path).exists()])
        acl = (self.root / "redis/users.acl").read_text(encoding="utf-8")
        self.assertNotIn("revoked", acl)
        self.assertNotIn("user agent", acl)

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
            self.assertEqual(self.run_init(REDIS_URL=old), default)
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
        shared, bridge = "synthetic-shared-credential", before["baileys", "operational"][0]
        for name in ("operational", "agent"):
            (self.root / name / "internal_token").write_text(shared, encoding="utf-8")
        for name in ("operational", "agent"):
            (self.root / name / "baileys_internal_token").write_text(bridge, encoding="utf-8")
        (self.root / "channel/auth_caller_token").write_text("synthetic-of-auth", encoding="utf-8")
        self.run_init()
        after = self.values()
        self.assertEqual(len({sent for sent, _ in after.values()}), len(after))
        for pair, (sent, accepted) in after.items():
            self.assertEqual(accepted[0], sent)
            # What was shared stays with one pair only, and what Auth sent with none.
            self.assertEqual(bridge in accepted, pair == ("baileys", "operational"), pair)
            self.assertNotIn(shared, accepted, pair)
        for path in self.script.RETIRED:
            self.assertFalse((self.root / path).exists(), path)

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


class KronIamTests(InitCase):
    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def secrets(self):
        return {client: self.read(f"{path}_secret") for client, path in self.script.CLIENTS.items()}

    def test_the_instance_has_its_own_secrets_and_keeps_them(self):
        self.run_init()
        names = ("kroniam/database_url", "kroniam/master_key", "kroniam/secret_key", "kroniam-postgres/operator_password")
        values = [self.read(name) for name in names]
        url = urlsplit(values[0])
        self.assertEqual((url.scheme, url.username, url.hostname, url.path), ("postgresql", "kroniam", "kroniam-postgres", "/kroniam"))
        self.assertEqual(url.password, self.read("kroniam-postgres/password"))
        self.assertEqual(len(base64.b64decode(values[1], validate=True)), 32)
        self.assertGreaterEqual(len(values[2]), 50)
        # The server's own password stays with the server.
        self.assertFalse([p for p in self.root.rglob("*") if p.is_file() and p.parent.name != "kroniam-postgres" and values[3] in p.read_text(encoding="utf-8")])
        self.run_init()
        self.assertEqual([self.read(name) for name in names], values)

    def test_the_manifests_separate_the_audiences_and_name_exact_addresses(self):
        self.run_init(BFF_PUBLIC_ORIGIN="https://crm.example.test")
        found = {api: tomllib.loads(self.read(f"kroniam/clients/{api}.toml")) for api in ("operational", "agent")}
        self.assertEqual(len({m["resource"] for m in found.values()}), 2)
        for api, manifest in found.items():
            web, client = manifest["clients"]
            self.assertEqual(web["redirect_uris"], ["https://crm.example.test/bff/callback"])
            self.assertEqual(web["post_logout_redirect_uris"], ["https://crm.example.test/login"])
            self.assertEqual((web["kind"], client["kind"]), ("web", "api"))
            self.assertNotIn("redirect_uris", client)
            for one in (web, client):
                secret = self.read(f"kroniam/clients/{one['secret_file']}")
                self.assertEqual(secret, self.secrets()[f"{api}-{one['name']}"])
        self.assertEqual(len(set(self.secrets().values())), 4)

    def test_the_audiences_are_those_of_compose(self):
        compose = "".join((SCRIPT.parents[1] / "compose" / name).read_text(encoding="utf-8") for name in ("backend.yml", "bff.yml"))
        self.run_init()
        for api in self.script.APPLICATIONS:
            resource = tomllib.loads(self.read(f"kroniam/clients/{api}.toml"))["resource"]
            self.assertEqual(compose.count(f"_RESOURCE: {resource}\n"), 2, api)

    def test_identifiers_come_from_the_registration_or_from_a_remote_operator(self):
        self.run_init()
        for client in self.script.CLIENTS:
            (self.root / "kroniam-clients" / client).write_text(f"local-{client}", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.script.connect_clients(self.root)
        local, remote = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2))
        (self.root / "kroniam-clients/organization").write_text(local, encoding="utf-8")
        self.script.connect_clients(self.root)
        self.assertEqual(self.read("bff/bff_agent_client_id"), "local-agent-web")
        self.assertEqual(self.read("operational/external_identity_client_id"), "local-operational-api")
        self.assertEqual({self.read(path) for path in self.script.ORGANIZATION}, {local})
        # What the version with Auth finds there after going back to it.
        self.assertEqual({path.name for path in (self.root / "kroniam-clients").iterdir()}, set(self.script.CLIENTS))
        clients = ", ".join(f"{client}=remote-{client}" for client in self.script.CLIENTS)
        self.run_init(KRONIAM_CLIENT_IDS=clients, KRONIAM_ORGANIZATION=remote)
        self.assertEqual(self.read("bff/bff_agent_client_id"), "remote-agent-web")
        self.assertEqual({self.read(path) for path in self.script.ORGANIZATION}, {remote})
        for wrong in ("agent-web=one", "agent-web", ",".join(f"{client}=" for client in self.script.CLIENTS)):
            with self.assertRaises(SystemExit):
                self.run_init(KRONIAM_CLIENT_IDS=wrong, KRONIAM_ORGANIZATION=remote)
        for wrong in ("", "principal"):
            with self.assertRaises(SystemExit):
                self.run_init(KRONIAM_CLIENT_IDS=clients, KRONIAM_ORGANIZATION=wrong)

    def test_a_rotation_changes_one_client_only(self):
        self.run_init()
        before = self.secrets()
        for path in self.root.rglob("*"):
            path.chmod(0o755)
        with patch.dict(os.environ, {}, clear=True), patch("builtins.print"):
            self.script.rotate_client("agent-api", self.root)
        after = self.secrets()
        self.assertEqual({client for client in before if before[client] != after[client]}, {"agent-api"})
        self.assertEqual(self.read("kroniam/clients/agent-api.secret"), after["agent-api"])
        with self.assertRaises(SystemExit):
            self.script.rotate_client("agent", self.root)


class TrustedProxyTests(unittest.TestCase):
    def test_only_the_network_of_the_gateway_is_trusted(self):
        spec = importlib.util.spec_from_file_location("kronflow_proxies", SCRIPT.with_name("trusted_proxies.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        routes = (
            "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
            "eth0\t00000000\t010015AC\t0003\t0\t0\t0\t00000000\n"
            "eth1\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n"
            "eth0\t000015AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n"
        )
        self.assertEqual(script.network("172.21.0.3", routes), "172.21.0.0/16")
        with self.assertRaises(SystemExit):
            script.network("10.0.0.3", routes)
