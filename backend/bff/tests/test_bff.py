"""Browser session, sign-in, renewal and sign-out without tokens in the browser."""

import asyncio
import base64
import hashlib
import hmac
import io
import json
import secrets
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, parse_qsl, urlsplit

import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError
from redis.exceptions import RedisError

from app import main as bff
from app import store as bff_store
from app.oidc import Unavailable

ORIGIN = "https://crm.example.test"
ISSUER = "https://id.example.test"
ORGANIZATION = "00000000-0000-4000-8000-0000000000aa"
SUBJECT = "00000000-0000-4000-8000-000000000009"
KEYS = {kid: rsa.generate_private_key(public_exponent=65537, key_size=2048) for kid in ("one", "two")}


class FakeRedis:
    """The few commands of the store, with real expiry and atomic scripts."""

    def __init__(self):
        self.data, self.until, self.guard, self.down = {}, {}, threading.RLock(), False

    def _get(self, key):
        if self.down:
            raise RedisError("down")
        if self.until.get(key, float("inf")) <= time.time():
            self.data.pop(key, None)
            self.until.pop(key, None)
        return self.data.get(key)

    def ping(self):
        self._get("")

    def close(self):
        pass

    def set(self, key, value, ex=None, nx=False):
        with self.guard:
            if self._get(key) is not None and nx:
                return None
            self.data[key], self.until[key] = value, time.time() + ex
            return True

    def getdel(self, key):
        with self.guard:
            value = self._get(key)
            self.data.pop(key, None)
            return value

    def hset(self, key, mapping):
        self._get(key)
        self.data.setdefault(key, {}).update(mapping)

    def hgetall(self, key):
        with self.guard:
            return dict(self._get(key) or {})

    def expire(self, key, seconds):
        with self.guard:
            if self._get(key) is None:
                return False
            self.until[key] = time.time() + seconds
            return True

    def sadd(self, key, value):
        self.data.setdefault(key, set()).add(value)

    def srem(self, key, *values):
        self.data.get(key, set()).difference_update(values)

    def smembers(self, key):
        return set(self._get(key) or ())

    def delete(self, *keys):
        with self.guard:
            for key in keys:
                self.data.pop(key, None)

    def pipeline(self, transaction):
        assert transaction
        return self

    def execute(self):
        pass

    def eval(self, script, count, *args):
        with self.guard:
            keys, values = args[:count], args[count:]
            if script == bff_store.RELEASE:
                if self._get(keys[0]) == values[0]:
                    self.delete(keys[0])
                return 0
            if script == bff_store.COUNT:
                self.set(keys[0], str(int(self._get(keys[0]) or 0) + 1), ex=values[0])
                return int(self.data[keys[0]])
            assert script == bff_store.SAVE
            if values[0] and self._get(keys[1]) != values[0] or self._get(keys[0]) is None:
                return 0
            self.data[keys[0]][values[1]] = values[2]
            return 1


class Answer(io.BytesIO):
    def __init__(self, status, body=b"{}", headers=None):
        super().__init__(body)
        self.status, self.headers = status, headers or {"content-type": "application/json"}


class World:
    """KronIAM, the authority and both APIs, seen through HTTP."""

    def __init__(self):
        self.codes, self.refreshes, self.live, self.revoked = {}, {}, {}, []
        self.calls, self.api_calls, self.renewals = [], [], 0
        self.provider_up = self.authority_up = True
        self.context = {
            "actor_id": 7,
            "tenants": [
                {
                    "tenant_id": n, "name": f"Tenant {n}", "slug": f"t{n}", "logo_url": "", "country": "CL",
                    "membership_id": n, "roles": ["TENANT_OWNER"], "permissions": ["crm.read"],
                    "subscription": {"plan": "pro", "status": "active", "entitlements": [], "current_period_end": None, "requires_paid_plan": False},
                    "second_factor_required": True,
                }
                for n in (3, 4)
            ],
        }
        self.cut_at = 0.0
        # What Operational answers to anything else: (status, body). And what it received.
        self.decision, self.asked = (200, {}), []
        self.claims, self.kid, self.answer = {}, "one", None
        self.metadata = {
            "issuer": ISSUER, "code_challenge_methods_supported": ["S256"],
            **{name: f"{ISSUER}/{name}" for name in (
                "authorization_endpoint", "token_endpoint", "jwks_uri", "revocation_endpoint", "end_session_endpoint", "introspection_endpoint",
            )},
        }

    def suspend(self):
        """KronIAM withdraws everything that it issued to the person, and tells nobody."""
        self.live.clear()
        self.refreshes.clear()

    def issue(self, client):
        access, refresh = "access-" + secrets.token_hex(12), "refresh-" + secrets.token_hex(12)
        self.live[access] = client
        self.refreshes[refresh] = client
        return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": 600}

    def send(self, url, data=None, headers=None, seconds=5):
        self.calls.append(url)
        if "/internal/identity/v1/" in url:
            if not self.authority_up:
                raise Unavailable
            assert headers["X-Internal-Token"] == "context-example"
            body = json.loads(data)
            action = url.split("/internal/identity/v1/")[1]
            self.asked.append((action, body, seconds))
            if action not in ("session", "sign-in"):
                status, answer = self.decision
                return status, {"success": True, "data": answer} if status == 200 else answer
            if self.context is None or body["issued_at"] <= self.cut_at:
                return 403, None
            return 200, {"success": True, "data": self.context}
        if not self.provider_up:
            raise Unavailable
        if url.endswith("openid-configuration"):
            return 200, self.metadata
        if url == self.metadata["jwks_uri"]:
            return 200, {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEYS[self.kid].public_key())), "kid": self.kid, "alg": "RS256", "use": "sig"}]}
        form = dict(parse_qsl(data.decode()))
        client = base64.b64decode(headers["Authorization"].removeprefix("Basic ")).decode().split(":")[0]
        if url == self.metadata["introspection_endpoint"]:
            return 200, {"active": self.live.get(form["token"]) == client}
        if url == self.metadata["revocation_endpoint"]:
            self.revoked.append(form["token"])
            self.live.pop(form["token"], None)
            self.refreshes.pop(form["token"], None)
            return 200, None
        if form["grant_type"] == "refresh_token":
            time.sleep(0.05)
            if self.refreshes.pop(form["refresh_token"], None) != client:
                return 400, None
            self.renewals += 1
            return 200, self.issue(client)
        query = self.codes.pop(form["code"], None)
        if (
            not query or query["client_id"] != client or query["resource"] != form["resource"]
            or query["redirect_uri"] != form["redirect_uri"]
            or base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode() != query["code_challenge"]
        ):
            return 400, None
        tokens, now = self.issue(client), int(time.time())
        claims = {
            "iss": ISSUER, "aud": client, "sub": SUBJECT, "iat": now, "exp": now + 300, "nonce": query["nonce"],
            "organization": ORGANIZATION, "acr": "2", "amr": ["pwd", "otp", "mfa"], "auth_time": now - 5,
            "email": "person@example.test", "name": "Persona Ejemplo", **self.claims,
        }
        return 200, {**tokens, "id_token": jwt.encode(claims, KEYS[self.kid], "RS256", {"kid": self.kid})}

    def open(self, call, timeout):
        headers = {name.lower(): value for name, value in call.header_items()}
        self.api_calls.append((call.get_method(), call.full_url, headers, call.data))
        if self.answer:
            return self.answer(call)
        client = self.live.get(headers["authorization"].removeprefix("Bearer "))
        wanted = "client-" + ("agent" if ":8002" in call.full_url else "operational")
        if client != wanted:
            raise urllib.error.HTTPError(call.full_url, 401, "", {}, io.BytesIO(b"{}"))
        return Answer(200, b'{"ok":true}', {"content-type": "application/json", "set-cookie": "a=b", "x-correlation-id": "c1"})


def configuration(**changes):
    values = dict(
        public_origin=ORIGIN, issuer=ISSUER, organization=ORGANIZATION, login_rate_per_minute=1000, redis_url="redis://localhost/0", session_keys=Fernet.generate_key().decode(),
        context_url="http://localhost:18091", context_token="context-example",
        operational_url="http://localhost:8001", operational_resource="https://operational.example.test",
        operational_client_id="client-operational", operational_client_secret="operational-example",
        agent_url="http://localhost:8002", agent_resource="https://agent.example.test",
        agent_client_id="client-agent", agent_client_secret="agent-example",
    )
    return bff.Settings(**{**values, **changes})


class BffCase(unittest.TestCase):
    def setUp(self):
        self.world, self.redis = World(), FakeRedis()
        self.settings = configuration()
        self.app = bff.create_app(self.settings, self.redis, send=self.world.send, opener=self.world)
        self.bff = self.app.state.bff

    def browser(self):
        return TestClient(self.app, base_url=ORIGIN, follow_redirects=False, raise_server_exceptions=False)

    def approve(self, location):
        """What the person does at the provider: returns the callback address."""
        query = {key: values[0] for key, values in parse_qs(urlsplit(location).query).items()}
        code = secrets.token_hex(8)
        self.world.codes[code] = query
        return f"/bff/callback?code={code}&state={query['state']}"

    def sign_in(self, client=None, return_to="/app/leads"):
        client = client or self.browser()
        first = client.get("/bff/login", params={"return_to": return_to})
        second = client.get(self.approve(first.headers["location"]))
        done = client.get(self.approve(second.headers["location"]))
        return client, done

    def ready(self):
        client, done = self.sign_in()
        self.assertEqual(done.headers["location"], "/app/leads")
        data = client.get("/bff/session").json()["data"]
        client.headers.update({"Origin": ORIGIN, "X-KronFlow-CSRF": data["csrf_token"], "X-Tenant-ID": "3"})
        return client, data

    def expire_access(self, client):
        session = self.bff.store.load(client.cookies["__Host-kronflow_session"])
        for api in bff.APIS:
            key = session["key"]
            self.redis.data[key][api] = self.bff.store.seal(key + api, {**session[api], "exp": 0})


class SignInTests(BffCase):
    def test_two_audiences_one_opaque_cookie_and_nothing_readable(self):
        client, done = self.sign_in()
        self.assertEqual((done.status_code, done.headers["location"]), (303, "/app/leads"))
        header = done.headers["set-cookie"]
        for part in ("__Host-kronflow_session=", "HttpOnly", "Secure", "SameSite=strict", "Path=/"):
            self.assertIn(part, header)
        body = client.get("/bff/session")
        self.assertEqual(body.headers["cache-control"], "no-store")
        self.assertEqual(body.json()["data"]["tenants"], [{"id": 3, "name": "Tenant 3"}, {"id": 4, "name": "Tenant 4"}])
        stored = repr(self.redis.data) + body.text + header
        for token in (*self.world.live, *self.world.refreshes):
            self.assertNotIn(token, stored)
        self.assertNotIn("person@example.test", repr(self.redis.data))
        self.assertNotIn(client.cookies["__Host-kronflow_session"], repr(self.redis.data))
        self.assertEqual(sorted(self.world.live.values()), ["client-agent", "client-operational"])

    def test_malicious_return_goes_home(self):
        for value in (
            "https://evil.example", "//evil.example", "/\\evil.example", "/app//evil.example", "/app/../login",
            "/app/%2f%2fevil.example", "/application", "javascript:alert(1)", "/app/home\n", "/app/x?next=//evil", "/bff/logout", "",
        ):
            with self.subTest(value):
                self.assertEqual(self.sign_in(return_to=value)[1].headers["location"], "/app/home")

    def test_callback_is_single_use_and_bound_to_its_browser(self):
        victim, attacker = self.browser(), self.browser()
        address = self.approve(victim.get("/bff/login").headers["location"])
        attacker.get("/bff/login")
        self.assertEqual(attacker.get(address).headers["location"], "/login?identity=expired")
        address = self.approve(victim.get("/bff/login").headers["location"])
        self.assertIn(ISSUER, victim.get(address).headers["location"])
        self.assertEqual(victim.get(address).headers["location"], "/login?identity=expired")
        for query in ("", "?state=unknown&code=a", "?state=a&state=b&code=c"):
            self.assertEqual(victim.get("/bff/callback" + query).headers["location"], "/login?identity=expired")

    def test_two_tabs_can_sign_in_at_the_same_time(self):
        client = self.browser()
        first, second = (client.get("/bff/login").headers["location"] for _ in range(2))
        for location in (first, second):
            following = client.get(self.approve(location)).headers["location"]
            self.assertEqual(client.get(self.approve(following)).headers["location"], "/app/home")
        self.assertEqual(client.get("/bff/session").status_code, 200)
        # The replaced session was closed and revoked, not abandoned.
        self.assertEqual(len(self.world.live), 2)

    def test_id_token_is_fully_validated(self):
        for claims in (
            {"iss": "https://other.example"}, {"aud": "client-other"}, {"aud": ["client-operational", "x"]},
            {"azp": "x"}, {"nonce": "x"}, {"exp": 1}, {"sub": ""}, {"at_hash": "x"},
            {"organization": "00000000-0000-4000-8000-0000000000bb"}, {"organization": None}, {"organization": [ORGANIZATION]},
        ):
            with self.subTest(claims):
                self.world.claims = claims
                client = self.browser()
                done = client.get(self.approve(client.get("/bff/login").headers["location"]))
                self.assertEqual(done.headers["location"], "/login?identity=failed")
                self.assertNotIn("__Host-kronflow_session", client.cookies)

    def test_rotated_key_is_found_and_foreign_key_is_refused(self):
        self.ready()
        self.world.kid = "two"
        self.ready()
        client = self.browser()
        address = self.approve(client.get("/bff/login").headers["location"])
        with patch.dict(KEYS, two=rsa.generate_private_key(public_exponent=65537, key_size=2048)):
            self.assertEqual(client.get(address).headers["location"], "/login?identity=failed")

    def test_second_authorization_must_be_the_same_person(self):
        client = self.browser()
        following = client.get(self.approve(client.get("/bff/login").headers["location"])).headers["location"]
        self.world.claims = {"sub": "someone-else"}
        self.assertEqual(client.get(self.approve(following)).headers["location"], "/login?identity=failed")
        self.assertEqual(self.world.live, {k: v for k, v in self.world.live.items() if v == "client-agent"})

    def test_errors_outside_the_cohort_and_outages(self):
        client = self.browser()
        state = parse_qs(urlsplit(client.get("/bff/login").headers["location"]).query)["state"][0]
        done = client.get("/bff/callback", params={"state": state, "error": "access_denied", "error_description": "<b>x"})
        self.assertEqual(done.headers["location"], "/login?identity=cancelled")
        context, self.world.context = self.world.context, None
        done = client.get(self.approve(client.get("/bff/login").headers["location"]))
        self.assertEqual(done.headers["location"], "/login?identity=denied")
        self.assertEqual(self.world.live, {})
        self.world.context, self.world.authority_up = context, False
        done = client.get(self.approve(client.get("/bff/login").headers["location"]))
        self.assertEqual(done.headers["location"], "/login?identity=unavailable")
        address = self.approve(client.get("/bff/login").headers["location"])
        self.redis.down = True
        self.assertEqual(client.get(address).headers["location"], "/login?identity=unavailable")
        self.assertEqual(client.get("/bff/login").headers["location"], "/login?identity=unavailable")
        self.redis.down = False
        self.world.provider_up, self.bff.provider._metadata = False, None
        self.assertEqual(client.get("/bff/login").headers["location"], "/login?identity=unavailable")

    def test_sign_ins_are_limited_by_address(self):
        settings = configuration(login_rate_per_minute=3, trusted_proxy_count=1)
        redis = FakeRedis()
        # Two processes share the count.
        apps = [bff.create_app(settings, redis, send=self.world.send, opener=self.world) for _ in range(2)]
        clients = [TestClient(app, base_url=ORIGIN, follow_redirects=False) for app in apps]

        def start(turn, forwarded="203.0.113.7"):
            answer = clients[turn % 2].get("/bff/login", headers={"X-Forwarded-For": forwarded})
            return answer.headers["location"].split("?")[0], answer.headers["location"].endswith("identity=limited")

        now = time.time() // 60 * 60 + 5
        with patch.object(bff_store.time, "time", lambda: now):
            self.assertEqual([start(turn)[1] for turn in range(5)], [False, False, False, True, True])
            # Whatever the client writes before the address of the proxy does not give it a new count.
            self.assertTrue(start(0, "198.51.100.1, 203.0.113.7")[1])
            self.assertFalse(start(0, "203.0.113.8")[1])
        logins = [key for key in redis.data if ":login:" in key and ":count:" not in key]
        self.assertEqual(len(logins), 4)
        self.assertNotIn("203.0.113", repr(redis.data))
        with patch.object(bff_store.time, "time", lambda: now + 60):
            self.assertFalse(start(0)[1])

    def test_how_and_when_they_entered_is_kept(self):
        client, data = self.ready()
        meta = self.bff.store.load(client.cookies["__Host-kronflow_session"])["meta"]
        self.assertEqual((meta["acr"], meta["amr"]), ("2", ["pwd", "otp", "mfa"]))
        self.assertAlmostEqual(meta["auth_time"], time.time() - 5, delta=5)
        self.assertNotIn("auth_time", data)

    def test_the_shape_of_the_token_does_not_matter(self):
        issue = self.world.issue

        def dotted(client):
            tokens = issue(client)
            access = tokens["access_token"].replace("-", ".") + ".signature"
            self.world.live[access] = self.world.live.pop(tokens["access_token"])
            return {**tokens, "access_token": access}

        self.world.issue = dotted
        client, _ = self.ready()
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)

    def test_issuer_parameter_is_enforced_when_announced(self):
        self.world.metadata["authorization_response_iss_parameter_supported"] = True
        client = self.browser()
        address = self.approve(client.get("/bff/login").headers["location"])
        self.assertEqual(client.get(address).headers["location"], "/login?identity=failed")
        address = self.approve(client.get("/bff/login").headers["location"])
        self.assertEqual(client.get(address + "&iss=https://other.example").headers["location"], "/login?identity=failed")
        address = self.approve(client.get("/bff/login").headers["location"])
        self.assertIn(ISSUER, client.get(address + "&iss=" + ISSUER).headers["location"])


class SessionTests(BffCase):
    def test_each_api_only_receives_its_own_token_and_safe_headers(self):
        client, _ = self.ready()
        client.headers.update({"X-KronFlow-Identity": "auth", "Authorization": "Bearer stolen", "X-Internal-Token": "x", "X-Ingest-Key": "x", "X-Forwarded-For": "1.1.1.1"})
        for api, port in (("operational", 8001), ("agent", 8002)):
            answer = client.get(f"/bff/api/{api}/leads/a%20b?limit=5&q=%2F")
            self.assertEqual(answer.status_code, 200)
            self.assertNotIn("a=b", answer.headers.get("set-cookie", ""))
            self.assertIn("sandbox", answer.headers["content-security-policy"])
            _, url, headers, _ = self.world.api_calls[-1]
            self.assertEqual(url, f"http://localhost:{port}/api/v1/leads/a%20b?limit=5&q=%2F")
            self.assertEqual(self.world.live[headers["authorization"].removeprefix("Bearer ")], "client-" + api)
            self.assertEqual((headers["x-tenant-id"], headers["x-kronflow-identity"]), ("3", "kroniam"))
            self.assertFalse(headers.keys() & {"cookie", "x-internal-token", "x-ingest-key", "x-forwarded-for", "x-kronflow-csrf", "origin"})

    def test_csrf_and_origin(self):
        client, data = self.ready()
        path, good = "/bff/api/operational/leads", data["csrf_token"]
        for headers, code in (
            ({"X-KronFlow-CSRF": ""}, "CSRF_FAILED"), ({"X-KronFlow-CSRF": good[:-1] + "ñ".encode().decode("latin1")}, "CSRF_FAILED"),
            ({"Origin": "https://evil.example"}, "ORIGIN_DENIED"), ({"Origin": "null"}, "ORIGIN_DENIED"),
            ({"Sec-Fetch-Site": "cross-site"}, "ORIGIN_DENIED"), ({"Sec-Fetch-Site": "same-site"}, "ORIGIN_DENIED"),
        ):
            for call in (lambda h: client.get(path, headers=h), lambda h: client.post(path, json={}, headers=h),
                         lambda h: client.post("/bff/logout", json={}, headers=h),
                         lambda h: client.post("/bff/tenant", json={"tenant_id": 4}, headers=h)):
                headers = {k: v.encode("latin1") for k, v in headers.items()} if isinstance(next(iter(headers.values())), str) else headers
                answer = call(headers)
                self.assertEqual((answer.status_code, answer.json()["code"]), (403, code))
        del client.headers["Origin"]
        self.assertEqual(client.post(path, json={}).status_code, 403)
        self.assertEqual(client.get(path).status_code, 200)
        self.assertEqual(client.get("/bff/session", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(len(self.world.api_calls), 1)

    def test_paths_cannot_leave_the_public_api(self):
        client, _ = self.ready()
        for path in ("../../internal/x", "%2e%2e/%2e%2e/internal", "a%2f..%2finternal", "a//b", "/internal", "a%5cb", "%252e%252e/x", "a%0d%0ab", ".%2e/x"):
            with self.subTest(path):
                import httpx

                url = httpx.URL(ORIGIN).copy_with(raw_path=b"/bff/api/operational/" + path.encode())
                answer = client.send(client.build_request("GET", url))
                self.assertIn(answer.status_code, (400, 404))
        self.assertEqual(client.get("/bff/api/internal/x").status_code, 404)
        self.assertEqual(self.world.api_calls, [])

    def test_many_tabs_share_one_renewal(self):
        client, _ = self.ready()
        self.expire_access(client)
        session = self.bff.store.load(client.cookies["__Host-kronflow_session"])
        with ThreadPoolExecutor(12) as pool:
            tokens = set(pool.map(lambda _: self.bff.token(session, "operational"), range(24)))
        self.assertEqual((len(tokens), self.world.renewals), (1, 1))
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)

    def test_revoked_access_is_renewed_once_and_revoked_session_ends(self):
        client, _ = self.ready()
        self.world.live = {}
        self.assertEqual(client.post("/bff/api/operational/leads", json={"a": 1}).status_code, 200)
        self.assertEqual([call[3] for call in self.world.api_calls], [b'{"a":1}'] * 2)
        self.world.live, self.world.refreshes = {}, {}
        answer = client.get("/bff/api/operational/leads")
        self.assertEqual((answer.status_code, answer.json()["code"]), (401, "SESSION_ENDED"))
        self.assertEqual(client.get("/bff/session").status_code, 204)

    def test_outages_deny_without_ending_the_session(self):
        client, _ = self.ready()
        self.expire_access(client)
        for name in ("provider_up", "authority_up"):
            setattr(self.world, name, False)
            self.assertEqual(client.get("/bff/api/operational/leads").status_code, 503)
            setattr(self.world, name, True)
        self.redis.down = True
        for answer in (client.get("/bff/session"), client.get("/bff/api/agent/x"), client.get("/bff/health")):
            self.assertEqual((answer.status_code, answer.json()["code"]), (503, "IDENTITY_UNAVAILABLE"))
        self.redis.down = False
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)
        self.assertEqual(self.world.renewals, 1)

    def test_authority_lost_during_a_renewal_keeps_the_new_token_unusable(self):
        client, _ = self.ready()
        self.expire_access(client)
        real, seen = self.world.send, []

        def send(url, data=None, headers=None, seconds=5):
            if url.endswith("/session"):
                seen.append(url)
                if len(seen) == 2:
                    raise Unavailable
            return real(url, data, headers)

        self.bff.send = send
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 503)
        self.assertEqual(self.world.api_calls, [])
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)

    def test_cut_of_authority_ends_older_sessions_even_after_relinking(self):
        client, _ = self.ready()
        self.world.cut_at = time.time()
        self.expire_access(client)
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 401)
        self.assertEqual(self.world.live, {})
        self.assertEqual(self.world.renewals, 0)

    def test_sign_out_during_a_renewal_does_not_revive_the_session(self):
        client, _ = self.ready()
        self.expire_access(client)
        session = self.bff.store.load(client.cookies["__Host-kronflow_session"])
        refresh = self.bff.provider.refresh

        def slow(api, token):
            tokens = refresh(api, token)
            self.bff.close(session)
            return tokens

        with patch.object(self.bff.provider, "refresh", slow), self.assertRaises(bff.Failure) as raised:
            self.bff.token(session, "operational")
        self.assertTrue(raised.exception.end)
        self.assertIsNone(self.bff.store.reload(session))
        self.assertEqual(self.world.live, {})

    def test_idle_absolute_and_tampered_sessions(self):
        client, _ = self.ready()
        cookie = client.cookies["__Host-kronflow_session"]
        session = self.bff.store.load(cookie)
        key = session["key"]
        self.assertAlmostEqual(self.redis.until[key] - time.time(), 3600, delta=5)
        saved = dict(self.redis.data[key])
        # Moving a sealed value to another slot is detected.
        self.redis.data[key]["agent"] = saved["operational"]
        self.assertEqual(client.get("/bff/session").status_code, 401)
        self.redis.data[key] = dict(saved, meta=self.bff.store.seal(key + "meta", {**session["meta"], "expires": time.time()}))
        self.redis.until[key] = time.time() + 99
        client.cookies.set("__Host-kronflow_session", cookie, domain="crm.example.test")
        self.assertEqual(client.get("/bff/session").status_code, 401)
        self.assertNotIn(key, self.redis.data)

    def test_tenant_change_is_authorized_and_survives_reload(self):
        client, _ = self.ready()
        self.assertEqual(client.post("/bff/tenant", json={"tenant_id": 4}).json()["data"]["tenant"]["id"], 4)
        # A tab keeps showing its own, and a new one opens with the last selected.
        self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 3)
        client.headers.pop("X-Tenant-ID")
        self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 4)
        self.assertEqual(client.post("/bff/tenant", json={"tenant_id": 5}).status_code, 403)
        self.assertEqual(client.post("/bff/tenant", json={"tenant_id": "4"}).status_code, 422)
        self.world.context["tenants"].pop()
        self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 3)
        for value in ("", "0", "x", "3,4"):
            self.assertEqual(client.get("/bff/api/operational/leads", headers={"X-Tenant-ID": value}).status_code, 403)

    def test_without_a_company_there_is_a_session_and_no_data(self):
        tenants = self.world.context["tenants"]
        for actor in (None, 7):
            with self.subTest(actor):
                self.world.context = {"actor_id": actor, "tenants": []}
                client, data = self.ready()
                self.assertEqual((data["tenant"], data["tenants"], data["permissions"]), (None, [], []))
                self.assertTrue(data["onboarding_required"])
                self.world.api_calls.clear()
                for api in bff.APIS:
                    for method in ("GET", "POST"):
                        answer = client.request(method, f"/bff/api/{api}/leads")
                        self.assertEqual((answer.status_code, answer.json()["code"]), (403, "COMPANY_REQUIRED"))
                self.assertEqual(client.post("/bff/tenant", json={"tenant_id": 3}).json()["code"], "TENANT_DENIED")
                self.assertEqual(self.world.api_calls, [])
                # The same session works as soon as they have one, and ends if they are blocked.
                self.world.context = {"actor_id": 7, "tenants": tenants}
                self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 3)
                self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)
                self.world.context = None
                self.assertEqual(client.get("/bff/api/operational/leads").json()["code"], "SESSION_ENDED")
                self.assertEqual(client.get("/bff/session").status_code, 204)
        self.world.context = {"actor_id": None, "tenants": []}
        client, _ = self.ready()
        self.assertEqual(client.post("/bff/logout", json={}).json()["data"]["revoked"], True)

    def test_a_malformed_context_is_an_outage(self):
        client, _ = self.ready()
        for context in ([], {}, {"actor_id": 7}, {"actor_id": 7, "tenants": None}):
            self.world.context = context
            self.assertEqual(client.get("/bff/session").status_code, 503)

    def test_sign_out_here_and_everywhere(self):
        (first, _), (second, _), (third, _) = self.ready(), self.ready(), self.ready()
        answer = first.post("/bff/logout", json={})
        data = answer.json()["data"]
        self.assertEqual(data["revoked"], True)
        self.assertEqual(parse_qs(urlsplit(data["end_session_url"]).query)["post_logout_redirect_uri"], [ORIGIN + "/login"])
        self.assertEqual((first.get("/bff/session").status_code, second.get("/bff/session").status_code), (204, 200))
        self.assertEqual(len(self.world.live), 4)
        second.post("/bff/logout", json={"everywhere": True})
        self.assertEqual((third.get("/bff/session").status_code, self.world.live, self.world.refreshes), (401, {}, {}))

    def test_sign_out_works_locally_without_the_provider(self):
        client, _ = self.ready()
        self.world.provider_up, self.bff.provider._metadata = False, None
        data = client.post("/bff/logout", json={}).json()["data"]
        self.assertEqual(data, {"end_session_url": None, "revoked": False})
        self.assertEqual(client.get("/bff/session").status_code, 204)

    def test_upstream_redirects_errors_and_size(self):
        client, _ = self.ready()

        def status(code):
            def answer(call):
                raise urllib.error.HTTPError(call.full_url, code, "", {"location": "https://evil.example"}, io.BytesIO(b'{"detail":"x"}'))
            return answer

        for code, wanted in ((307, 502), (404, 404), (422, 422), (401, 502)):
            self.world.answer = status(code)
            answer = client.get("/bff/api/operational/leads")
            self.assertEqual(answer.status_code, wanted)
            self.assertNotIn("location", answer.headers)

        def refused(_):
            raise ConnectionRefusedError

        self.world.answer = refused
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 503)
        with patch.object(bff, "MAX_BODY_BYTES", 10):
            self.assertEqual(client.post("/bff/api/operational/leads", content=b"x" * 11).status_code, 413)


class WithdrawalTests(BffCase):
    """What a suspension or a change of role does to an open tab and to an answer in progress."""

    def watch(self, client):
        # The wait itself is measured in the laboratory, with a real clock.
        with patch.object(bff, "CHECK_SECONDS", 0):
            return client.get("/bff/session/watch")

    def assert_closed(self, client):
        self.assertEqual(self.redis.smembers(self.bff.store._index(SUBJECT)), set())
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 401)

    def test_an_idle_tab_learns_every_withdrawal(self):
        def cut():
            self.world.cut_at = time.time() + 1

        def leave():
            self.world.context = None

        for case in (self.world.suspend, cut, leave):
            with self.subTest(case.__name__):
                client, _ = self.ready()
                self.assertEqual(self.watch(client).status_code, 200)
                case()
                answer = self.watch(client)
                self.assertEqual((answer.status_code, answer.json()["code"]), (401, "SESSION_ENDED"))
                # It answers late: by then the cookie may be that of a new session.
                self.assertNotIn("set-cookie", answer.headers)
                self.assertIn("set-cookie", client.get("/bff/session").headers)
                self.assert_closed(client)
                self.world.cut_at, self.world.context = 0.0, self.world.context or World().context

    def test_the_session_does_not_wait_for_the_token_to_expire(self):
        client, _ = self.ready()
        self.world.suspend()
        self.assertEqual(client.get("/bff/session").status_code, 401)
        self.assert_closed(client)

    def test_a_tab_learns_its_new_role_plan_and_tenant(self):
        client, _ = self.ready()
        tenant = self.world.context["tenants"][0]
        tenant.update(roles=["VIEWER"], permissions=[], subscription={**tenant["subscription"], "plan": "free"})
        found = self.watch(client).json()["data"]
        self.assertEqual((found["roles"], found["permissions"], found["subscription"]["plan"]), (["VIEWER"], [], "free"))
        # Another tab shows the other tenant, whatever this one selected last.
        self.assertEqual(client.get("/bff/session/watch", headers={"X-Tenant-ID": "4"}).json()["data"]["tenant"]["id"], 4)
        del self.world.context["tenants"][0]
        self.assertEqual(self.watch(client).json()["data"]["tenant"]["id"], 4)
        refused = client.get("/bff/api/operational/leads")
        self.assertEqual((refused.status_code, refused.json()["code"]), (403, "TENANT_DENIED"))

    def test_waiting_is_not_activity_and_an_outage_ends_nothing(self):
        client, _ = self.ready()
        (key,) = self.redis.smembers(self.bff.store._index(SUBJECT))
        until = self.redis.until[key]
        time.sleep(0.01)
        self.watch(client)
        self.assertEqual(self.redis.until[key], until)
        self.world.provider_up = False
        self.assertEqual(self.watch(client).status_code, 503)
        # Reloading the CRM must not look like a sign-out.
        self.assertEqual(client.get("/bff/session").status_code, 200)
        self.expire_access(client)
        self.assertEqual(client.get("/bff/session").status_code, 200)
        self.world.provider_up = True
        self.assertEqual(self.watch(client).status_code, 200)

    def download(self, client, change=lambda: None):
        """The body that reaches the browser when `change` happens after the first part."""
        part = b"x" * 65_536

        class Long(Answer):
            sent = 0

            def read(self, size=-1):
                self.sent += 1
                if self.sent == 2:
                    change()
                return part if self.sent < 5 else b""

        session = self.bff.store.load(client.cookies["__Host-kronflow_session"])
        granted = self.bff.grant(session, self.bff.confirm(session), 3)
        received = 0
        with patch.object(bff, "CHECK_SECONDS", 0):
            try:
                for chunk in self.bff.content(session, Long(200), 3, granted, time.monotonic() - 1):
                    received += len(chunk)
            except bff.Failure as failure:
                return received, failure.code
        return received, None

    def test_the_browser_never_takes_a_cut_answer_for_a_complete_one(self):
        client, _ = self.ready()

        class Broken(Answer):
            def read(self, size=-1):
                if self.closed_early:
                    raise ConnectionResetError
                self.closed_early = True
                return b"x"

            closed_early = False

        headers = {**client.headers, "cookie": "; ".join(f"{name}={value}" for name, value in client.cookies.items())}
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1", "method": "GET", "scheme": "https",
            "path": "/bff/api/operational/leads", "raw_path": b"/bff/api/operational/leads", "query_string": b"", "root_path": "",
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
            "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 443),
        }
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        self.world.answer = lambda _: Broken(200)
        with self.assertRaises(Exception):
            asyncio.run(self.app(scope, receive, send))
        self.assertEqual((sent[0]["status"], [m["body"] for m in sent[1:]]), (200, [b"x"]))
        # The server closes the connection only if nobody says that this was the end.
        self.assertTrue(sent[-1]["more_body"])

    def test_signing_in_again_closes_the_session_it_replaces(self):
        """KronIAM may be another site, and then the browser does not send the Strict cookie on the way back."""
        client, _ = self.ready()
        client.post("/bff/tenant", json={"tenant_id": 4})
        left = client.cookies["__Host-kronflow_session"]
        first = client.get("/bff/login")
        client.cookies.delete("__Host-kronflow_session")
        second = client.get(self.approve(first.headers["location"]))
        client.get(self.approve(second.headers["location"]))
        self.assertIsNone(self.bff.store.load(left))
        self.assertEqual(len(self.redis.smembers(self.bff.store._index(SUBJECT))), 1)
        self.assertEqual(client.get("/bff/session", headers={"X-Tenant-ID": ""}).json()["data"]["tenant"]["id"], 4)

    def test_a_long_answer_stops_with_the_access(self):
        def viewer():
            self.world.context["tenants"][0]["permissions"] = []

        def leave():
            del self.world.context["tenants"][0]

        def offline():
            self.world.provider_up = False

        client, _ = self.ready()
        self.assertEqual(self.download(client), (4 * 65_536, None))
        for change, code in (
            (viewer, "ACCESS_CHANGED"), (leave, "TENANT_DENIED"), (offline, "IDENTITY_UNAVAILABLE"), (self.world.suspend, "SESSION_ENDED"),
        ):
            with self.subTest(change.__name__):
                self.world.context, self.world.provider_up = World().context, True
                self.assertEqual(self.download(client, change), (65_536, code))
        self.assert_closed(client)


class CompanyTests(BffCase):
    """What a person may do before having a company."""

    TOKEN = "t" * 43

    def newcomer(self):
        context, self.world.context = self.world.context, {"actor_id": None, "tenants": []}
        client, _ = self.sign_in()
        data = client.get("/bff/session").json()["data"]
        client.headers.update({"Origin": ORIGIN, "X-KronFlow-CSRF": data["csrf_token"]})
        self.assertTrue(data["onboarding_required"])
        return client, context

    def test_signing_in_says_who_they_are_once(self):
        for claim, wanted in ((True, True), (None, False), ("true", False), (1, False)):
            with self.subTest(claim):
                self.world.claims, self.world.asked = {"email_verified": claim}, []
                self.ready()
                (told,) = [body for action, body, _ in self.world.asked if action == "sign-in"]
                self.assertEqual((told["email"], told["name"], told["email_verified"]), ("person@example.test", "Persona Ejemplo", wanted))
                self.assertEqual((told["issuer"], told["subject"]), (ISSUER, SUBJECT))
                for action, body, _ in self.world.asked:
                    if action == "session":
                        self.assertEqual(set(body), {"issuer", "subject", "issued_at"})

    def test_a_new_company_opens_in_the_same_session(self):
        client, context = self.newcomer()
        self.world.decision, self.world.context = (200, {"tenant_id": 4, "created": True}), context
        answer = client.post("/bff/companies", json={"name": "Café", "country": "CL"})
        self.assertEqual((answer.status_code, answer.json()["data"]["tenant"]["id"]), (200, 4))
        action, body, seconds = next(item for item in self.world.asked if item[0] == "companies")
        self.assertEqual(body["company"], {"name": "Café", "legal_name": "", "tax_id": "", "country": "CL"})
        self.assertEqual((body["subject"], seconds), (SUBJECT, bff.COMPANY_SECONDS))
        self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 4)

    def test_the_browser_does_not_say_who_it_is(self):
        client, _ = self.newcomer()
        self.world.asked = []
        for path, body in (
            ("companies", {"name": "A", "subject": "other"}), ("companies", {"name": "A", "plan": "pro"}), ("companies", {"name": ""}),
            ("companies", {}), ("invitations/accept", {"token": self.TOKEN, "email": "x@example.test"}), ("invitations/accept", {"token": "short"}),
            ("platform/plan", {"input": {}, "second_factor_at": 1}), ("platform/plan", {"input": {"a": {"b": 1}}}),
            ("me/erase", {}), ("me/erase", {"confirmed": False}),
        ):
            with self.subTest(path, body=body):
                self.assertEqual(client.post(f"/bff/{path}", json=body).status_code, 422)
        for headers in ({"X-KronFlow-CSRF": "x"}, {"Origin": "https://evil.example"}):
            for path, body in (("companies", {"name": "A"}), ("invitations/accept", {"token": self.TOKEN}), ("platform/plan", {}), ("me/export", {}),
                               ("me/erase", {"confirmed": True})):
                self.assertEqual(client.post(f"/bff/{path}", json=body, headers=headers).status_code, 403)
        self.assertEqual(client.post("/bff/invitations/approve", json={"token": self.TOKEN}).status_code, 422)
        self.assertEqual(self.browser().post("/bff/companies", json={"name": "A"}, headers={"Origin": ORIGIN}).status_code, 401)
        self.assertEqual({action for action, _, _ in self.world.asked}, set())

    def test_a_refusal_explains_itself_and_anything_else_does_not(self):
        client, _ = self.newcomer()
        refusal = {"error_code": "OPERATIONAL_409_COMPANY_LIMIT", "detail": "Llegaste al máximo."}
        for decision, wanted in (
            ((409, refusal), (409, "COMPANY_LIMIT", "Llegaste al máximo.")),
            ((403, {"error_code": "IDENTITY_DENIED", "detail": "No."}), (403, "IDENTITY_DENIED", "No.")),
            ((409, None), (503, "IDENTITY_UNAVAILABLE", None)), ((500, refusal), (503, "IDENTITY_UNAVAILABLE", None)),
            ((401, refusal), (503, "IDENTITY_UNAVAILABLE", None)), ((409, {"error_code": "a<b>"}), (503, "IDENTITY_UNAVAILABLE", None)),
            ((200, None), (503, "IDENTITY_UNAVAILABLE", None)),
        ):
            with self.subTest(decision):
                self.world.decision = decision
                answer = client.post("/bff/companies", json={"name": "A"})
                body = answer.json()
                self.assertEqual((answer.status_code, body["code"]), wanted[:2])
                self.assertIn(wanted[2] or "No pudimos", body["message"])
        # The session is still there.
        self.assertEqual(client.get("/bff/session").status_code, 200)

    def test_an_invitation_opens_its_company_only_when_accepted(self):
        client, context = self.newcomer()
        seen = {"company": "Café", "standing": "accept"}
        self.world.decision = (200, seen)
        self.assertEqual(client.post("/bff/invitations/preview", json={"token": self.TOKEN}).json()["data"], {"invitation": seen, "session": None})
        self.world.decision = (200, {"tenant_id": None, "standing": "waiting"})
        self.assertIsNone(client.post("/bff/invitations/accept", json={"token": self.TOKEN}).json()["data"]["session"])
        self.world.decision, self.world.context = (200, {"tenant_id": 4, "standing": "accepted"}), context
        done = client.post("/bff/invitations/accept", json={"token": self.TOKEN}).json()["data"]
        self.assertEqual(done["session"]["tenant"]["id"], 4)
        self.assertEqual([action for action, _, _ in self.world.asked if action.startswith("inv")],
                         ["invitations/preview", "invitations/accept", "invitations/accept"])
        # The page keeps the token: signing in comes back to it without one.
        for path in ("/invitation", "/platform"):
            self.assertEqual(self.sign_in(return_to=path)[1].headers["location"], path)
        self.assertEqual(self.sign_in(return_to="/invitation#token=x")[1].headers["location"], "/app/home")

    def test_the_administration_carries_the_second_factor_of_the_session(self):
        for acr, given in (("2", True), ("1", False)):
            self.world.claims = {"acr": acr}
            client, _ = self.newcomer()
            self.world.decision = (200, {"plan": "pro"})
            order = {"tenant_id": 9, "plan": "pro"}
            self.assertEqual(client.post("/bff/platform/plan", json={"input": order}).json()["data"]["plan"], "pro")
            action, body, _ = self.world.asked[-1]
            self.assertEqual((action, body["input"], body["second_factor_at"] is not None), ("platform/plan", order, given))
            asked = len(self.world.asked)
            for hostile in ("..%2Fsession", "Plan", "a-b-c"):
                self.assertEqual(client.post(f"/bff/platform/{hostile}", json={}).status_code, 404)
            self.assertEqual(len(self.world.asked), asked)
            self.world.context = World().context

    def test_who_administers_and_their_picture_are_in_the_session(self):
        client = self.sign_in()[0]
        found = client.get("/bff/session").json()["data"]
        self.assertEqual((found["administrator"], found["user"]["profile"]["avatar_url"]), (False, ""))
        self.world.context.update(administrator=True, avatar_url="/media/a.webp")
        found = client.get("/bff/session").json()["data"]
        self.assertEqual((found["administrator"], found["user"]["profile"]["avatar_url"]), (True, "/media/a.webp"))
        self.assertEqual(found["account_url"], ISSUER + "/account/")

    def test_leaving_ends_every_session_and_a_refusal_none(self):
        client, _ = self.newcomer()
        self.world.decision = (200, {"profile": None})
        self.assertEqual(client.post("/bff/me/export").json()["data"], {"profile": None})
        self.world.decision = (409, {"error_code": "LAST_OWNER_REQUIRED", "detail": "Nombra antes a otra."})
        self.assertEqual(client.post("/bff/me/erase", json={"confirmed": True}).status_code, 409)
        self.assertEqual(client.get("/bff/session").status_code, 200)
        self.world.decision = (200, {"erased": True})
        done = client.post("/bff/me/erase", json={"confirmed": True})
        self.assertEqual((done.status_code, done.headers["set-cookie"].split(";")[0].endswith('=""')), (200, True))
        self.assertEqual(self.redis.smembers(next((k for k in self.redis.data if "person" in k or "subject" in k), "none")), set())
        self.assertEqual([k for k in self.redis.data if ":session:" in k], [])

    def test_creating_an_account_only_when_the_provider_allows_it(self):
        for values, prompt in ((None, None), (["login"], None), (["login", "create"], ["create"])):
            self.world.metadata["prompt_values_supported"] = values
            self.bff.provider._metadata = None
            query = parse_qs(urlsplit(self.browser().get("/bff/login?create=1").headers["location"]).query)
            self.assertEqual(query.get("prompt"), prompt)
        self.assertEqual(parse_qs(urlsplit(self.browser().get("/bff/login?create=1&again=1").headers["location"]).query)["prompt"], ["login"])

    def test_companies_and_invitations_are_limited_by_address(self):
        self.app = bff.create_app(configuration(company_rate_per_hour=2, invitation_rate_per_minute=3), self.redis, send=self.world.send, opener=self.world)
        self.bff = self.app.state.bff
        client, _ = self.newcomer()
        now = time.time() // 3600 * 3600 + 5
        with patch.object(bff_store.time, "time", lambda: now):
            self.world.decision = (409, {"error_code": "COMPANY_LIMIT", "detail": "No."})
            self.assertEqual([client.post("/bff/companies", json={"name": "A"}).status_code for _ in range(3)], [409, 409, 429])
            call = lambda: client.post("/bff/invitations/preview", json={"token": self.TOKEN}).status_code
            self.assertEqual([call() for _ in range(4)], [409, 409, 409, 429])
        with patch.object(bff_store.time, "time", lambda: now + 60):
            self.assertEqual(client.post("/bff/companies", json={"name": "A"}).status_code, 429)
            self.assertEqual(call(), 409)


class SecondFactorTests(BffCase):
    def test_who_manages_needs_it_before_entering(self):
        self.world.claims = {"acr": "1", "amr": ["pwd"]}
        for claims in ({"acr": "1", "amr": ["pwd"]}, {"acr": None}, {"acr": 2}, {"acr": "3"}):
            with self.subTest(claims):
                self.world.claims = claims
                client, data = self.ready()
                self.assertTrue(data["second_factor_required"])
                self.assertEqual(data["permissions"], [])
                self.assertEqual(data["second_factor_url"], ISSUER + "/account/second-factor/")
                self.world.api_calls.clear()
                refused = client.get("/bff/api/operational/leads", headers={"X-KronFlow-Sign-In": "2 1 forged"})
                self.assertEqual((refused.status_code, refused.json()["code"]), (403, "SECOND_FACTOR_REQUIRED"))
                self.assertEqual(self.world.api_calls, [])

    def test_others_enter_without_it(self):
        self.world.claims = {"acr": "1", "amr": ["pwd"]}
        self.world.context["tenants"][0]["second_factor_required"] = False
        client, data = self.ready()
        self.assertFalse(data["second_factor_required"])
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 200)
        # An authority that does not say it is not a permission.
        del self.world.context["tenants"][0]["second_factor_required"]
        self.assertEqual(client.get("/bff/api/operational/leads").status_code, 403)

    def test_the_proof_is_signed_for_one_token(self):
        client, _ = self.ready()
        client.get("/bff/api/operational/leads", headers={"X-KronFlow-Sign-In": "2 1 forged"})
        _, _, headers, _ = self.world.api_calls[-1]
        level, at, signature = headers["x-kronflow-sign-in"].split(" ")
        digest = hashlib.sha256(headers["authorization"].removeprefix("Bearer ").encode()).hexdigest()
        expected = hmac.new(b"context-example", f"kronflow-sign-in {digest} 2 {at}".encode(), hashlib.sha256).hexdigest()
        self.assertEqual((level, signature), ("2", expected))
        self.world.claims = {"auth_time": None}
        client, _ = self.ready()
        client.get("/bff/api/operational/leads")
        self.assertNotIn("x-kronflow-sign-in", self.world.api_calls[-1][2])

    def again(self, client, **claims):
        first = client.get("/bff/login", params={"return_to": "/app/leads", "again": "true"})
        self.assertEqual(parse_qs(urlsplit(first.headers["location"]).query)["prompt"], ["login"])
        self.world.claims = claims
        second = client.get(self.approve(first.headers["location"]))
        if "client-agent" not in second.headers["location"]:
            return second.headers["location"]
        # Once is enough: the second application must not ask for the password too.
        self.assertNotIn("prompt", parse_qs(urlsplit(second.headers["location"]).query))
        return client.get(self.approve(second.headers["location"])).headers["location"]

    def test_signing_in_again_keeps_the_tenant_and_checks_what_came_back(self):
        client, _ = self.ready()
        client.post("/bff/tenant", json={"tenant_id": 4})
        self.assertEqual(self.again(client), "/app/leads")
        client.headers.pop("X-Tenant-ID")
        self.assertEqual(client.get("/bff/session").json()["data"]["tenant"]["id"], 4)
        self.assertEqual(self.again(client, acr="1"), "/second-factor")
        for at in (int(time.time()) - 3600, None, "now"):
            self.assertEqual(self.again(client, auth_time=at), "/login?identity=failed")


class ConfigurationTests(unittest.TestCase):
    def test_unsafe_configuration_does_not_start(self):
        for changes in (
            {"public_origin": "http://crm.example.test"}, {"public_origin": ORIGIN + "/crm"}, {"issuer": ISSUER + "/"},
            {"agent_url": "http://agent:8002"}, {"agent_resource": "https://operational.example.test"},
            {"internal_issuer_url": "http://kroniam:8000"}, {"internal_issuer_url": "http://kroniam:8000/", "private_hosts": "kroniam"},
            {"issuer": "http://kroniam:8000", "private_hosts": "kroniam"},
            {"public_origin": "http://crm", "private_hosts": "crm"},
            {"agent_client_id": "client-operational"}, {"agent_client_secret": "operational-example"}, {"context_token": ""},
            {"organization": ""}, {"login_rate_per_minute": 0}, {"company_rate_per_hour": 0}, {"invitation_rate_per_minute": 0},
        ):
            with self.subTest(changes), self.assertRaises(ValidationError) as raised:
                configuration(**changes)
            self.assertNotIn("operational-example", str(raised.exception))

    def test_the_private_address_never_reaches_the_browser(self):
        internal, sent = "http://kroniam:8000", []
        settings = configuration(internal_issuer_url=internal, agent_url="http://agent:8002", private_hosts="kroniam,agent")
        self.assertEqual(configuration().internal_issuer_url, ISSUER)
        metadata = {
            "issuer": ISSUER, "code_challenge_methods_supported": ["S256"],
            **{name: f"{ISSUER}/{name}" for name in ("authorization_endpoint", "end_session_endpoint")},
            **{name: f"{internal}/{name}" for name in ("token_endpoint", "jwks_uri", "revocation_endpoint", "introspection_endpoint")},
        }

        def answer(url, data=None, headers=None):
            sent.append(url)
            return 200, metadata

        def provider():
            return bff.Bff(settings, FakeRedis(), send=answer).provider

        self.assertTrue(provider().authorization_url("agent", "s", "n", "v").startswith(ISSUER + "/authorization_endpoint?"))
        self.assertTrue(provider().end_session_url(ORIGIN + "/login").startswith(ISSUER + "/end_session_endpoint"))
        self.assertEqual(set(sent), {internal + "/.well-known/openid-configuration"})
        # Each address only where it belongs, and always the public issuer.
        for name, value in (
            ("issuer", internal), ("authorization_endpoint", internal + "/a"), ("end_session_endpoint", internal + "/a"),
            ("token_endpoint", ISSUER + "/t"), ("jwks_uri", "http://other:8000/j"), ("revocation_endpoint", "https://kroniam:8000/r"),
            ("introspection_endpoint", ISSUER + "/i"),
        ):
            with self.subTest(name), patch.dict(metadata, {name: value}), self.assertRaises(Unavailable):
                provider().metadata()

    def test_session_key_rotation_keeps_sessions(self):
        old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        redis = FakeRedis()
        cookie = bff_store.Store(redis, [old], 60, 300).create({"sub": SUBJECT}, {"operational": {"a": 1}, "agent": {"a": 2}})
        self.assertTrue(bff_store.Store(redis, [new, old], 60, 300).load(cookie))
        self.assertIsNone(bff_store.Store(redis, [new], 60, 300).load(cookie))

    def test_secrets_come_from_files_and_an_empty_variable_does_not_hide_them(self):
        values = {name: getattr(configuration(), name) for name in ("redis_url", "session_keys")}
        with TemporaryDirectory() as folder:
            for name, value in values.items():
                Path(folder, f"bff_{name}").write_text(value.get_secret_value(), encoding="utf8")
            with patch.dict(bff.Settings.model_config, secrets_dir=folder), patch.dict("os.environ", BFF_SESSION_KEYS=""):
                settings = configuration(redis_url=values["redis_url"], session_keys=values["session_keys"])
                self.assertEqual(settings.session_keys, values["session_keys"])
                fields = {name: getattr(settings, name) for name in bff.Settings.model_fields if name not in values}
                self.assertEqual(bff.Settings(**fields), settings)


class ContractTests(BffCase):
    def test_the_routes_are_a_closed_list(self):
        """A new route here is a decision: business logic belongs to the APIs."""
        found = {(route.path, *sorted(route.methods)) for route in self.app.routes}
        self.assertEqual(found, {
            ("/bff/health", "GET"), ("/bff/login", "GET"), ("/bff/callback", "GET"), ("/bff/session", "GET"), ("/bff/session/watch", "GET"),
            ("/bff/tenant", "POST"), ("/bff/logout", "POST"),
            ("/bff/companies", "POST"), ("/bff/platform/{action}", "POST"),
            ("/bff/me/export", "POST"), ("/bff/me/erase", "POST"), ("/bff/invitations/{action}", "POST"),
            ("/bff/api/{api}/{path:path}", "DELETE", "GET", "PATCH", "POST", "PUT"),
        })

    def test_no_database_and_no_code_of_operational(self):
        root = Path(bff.__file__).parents[1]
        installed = (root / "requirements.txt").read_text(encoding="utf8").lower()
        for name in ("sqlalchemy", "psycopg", "alembic"):
            self.assertNotIn(name, installed)
        self.assertEqual({p.name for p in (root / "app").glob("*.py")}, {
            "__init__.py", "json_logs.py", "main.py", "oidc.py", "store.py", "transport.py",
        })

    def test_the_last_barrier_of_the_logs(self):
        for private in ("person@example.test", secrets.token_urlsafe(32), "/bff/callback?code=a&state=b"):
            self.assertNotIn(private.split("?")[-1], bff.redact(f"failed {private} end"))


if __name__ == "__main__":
    unittest.main()
