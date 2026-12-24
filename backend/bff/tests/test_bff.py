"""Browser session, sign-in, renewal and sign-out without tokens in the browser."""

import base64
import hashlib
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
                }
                for n in (3, 4)
            ],
        }
        self.cut_at = 0.0
        self.claims, self.kid, self.answer = {}, "one", None
        self.metadata = {
            "issuer": ISSUER, "code_challenge_methods_supported": ["S256"],
            **{name: f"{ISSUER}/{name}" for name in (
                "authorization_endpoint", "token_endpoint", "jwks_uri", "revocation_endpoint", "end_session_endpoint",
            )},
        }

    def issue(self, client):
        access, refresh = "access-" + secrets.token_hex(12), "refresh-" + secrets.token_hex(12)
        self.live[access] = client
        self.refreshes[refresh] = client
        return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": 600}

    def send(self, url, data=None, headers=None):
        self.calls.append(url)
        if url.endswith("/internal/identity/v1/session"):
            if not self.authority_up:
                raise Unavailable
            assert headers["X-Internal-Token"] == "context-example"
            body = json.loads(data)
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

        def send(url, data=None, headers=None):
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


class ConfigurationTests(unittest.TestCase):
    def test_unsafe_configuration_does_not_start(self):
        for changes in (
            {"public_origin": "http://crm.example.test"}, {"public_origin": ORIGIN + "/crm"}, {"issuer": ISSUER + "/"},
            {"agent_url": "http://agent:8002"}, {"agent_resource": "https://operational.example.test"},
            {"internal_issuer_url": "http://kroniam:8000"}, {"internal_issuer_url": "http://kroniam:8000/", "private_hosts": "kroniam"},
            {"issuer": "http://kroniam:8000", "private_hosts": "kroniam"},
            {"public_origin": "http://crm", "private_hosts": "crm"},
            {"agent_client_id": "client-operational"}, {"agent_client_secret": "operational-example"}, {"context_token": ""},
            {"organization": ""}, {"login_rate_per_minute": 0},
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
            **{name: f"{internal}/{name}" for name in ("token_endpoint", "jwks_uri", "revocation_endpoint")},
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
            ("/bff/health", "GET"), ("/bff/login", "GET"), ("/bff/callback", "GET"), ("/bff/session", "GET"),
            ("/bff/tenant", "POST"), ("/bff/logout", "POST"),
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
