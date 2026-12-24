"""Exercise the gateway of a disposable Compose project: its routes, and nothing else. Called by smoke.py."""

import base64
import json
import os
import secrets
import socket
import ssl
import struct
import subprocess
import time
import uuid
from http.client import HTTPSConnection

PORT = int(os.getenv("GATEWAY_PORT") or 8443)
LANDING = os.getenv("GATEWAY_LANDING_HOST") or "kronflow.localhost"
CRM = os.getenv("GATEWAY_CRM_HOST") or "crm.kronflow.localhost"
API = os.getenv("GATEWAY_API_HOST") or "api.kronflow.localhost"
IDENTITY = os.getenv("GATEWAY_IDENTITY_HOST") or "id.kronflow.localhost"
MISSING = 999999999


class Gateway:
    def __init__(self, compose):
        self.compose = compose
        certificate = self.docker("exec", "-T", "gateway", "cat", "/etc/kronflow/tls/tls.crt")
        self.tls = ssl.create_default_context(cadata=certificate)

    def docker(self, *args):
        run = subprocess.run([*self.compose, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert run.returncode == 0, (args, run.stderr[-500:])
        return run.stdout

    def origin(self, host):
        return f"https://{host}:{PORT}"

    def connect(self, server_name):
        # Not every system resolves *.localhost, so the address is fixed and only the name travels.
        return self.tls.wrap_socket(socket.create_connection(("127.0.0.1", PORT), timeout=30), server_hostname=server_name)

    def request(self, host, path, method="GET", body=None, headers=None):
        connection = HTTPSConnection(host, PORT)
        connection.sock = self.connect(host if host in (LANDING, CRM, API, IDENTITY) else CRM)
        try:
            if isinstance(body, dict):
                body, headers = json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response, response.read()
        finally:
            connection.close()

    def wait(self, host, path):
        """Docker's DNS takes a few seconds to know a container that has just started."""
        deadline = time.monotonic() + 30
        while True:
            response, body = self.request(host, path)
            if response.status == 200:
                return body
            assert time.monotonic() < deadline, f"The gateway does not find {host}{path}: {response.status}"
            time.sleep(0.5)

    def json(self, *args, **kwargs):
        response, body = self.request(*args, **kwargs)
        assert response.status < 300, (args[:2], response.status, body[:300])
        data = json.loads(body)
        return data.get("data", data)


def answered_by_gateway(body):
    return b"<center>nginx</center>" in body


def check_routes(gateway):
    """Each route reaches its service. The paths are known to that service only."""
    for host, path, payload, status, marker in (
        (LANDING, "/", None, 200, b"<html"),
        (LANDING, "/product/api/v1/contact/csrf/", None, 200, b"csrfToken"),
        (CRM, "/login", None, 200, b"<html"),
        (CRM, "/auth/api/v1/auth/options/", None, 200, b"signup_enabled"),
        (CRM, "/operational/api/v1/leads", None, 401, b"operational-401"),
        (CRM, "/agent/api/v1/context/status", None, 401, b"agent-core-401"),
        # These paths exist in Operational only: any other service would answer 404.
        (API, f"/api/v1/public/webchat/{MISSING}/messages", {}, 422, b"platform-422"),
        (API, "/api/v1/public/webhooks/commerce/shopify", {}, 422, b"platform-422"),
        (API, f"/api/v1/forms/{MISSING}/submissions", {}, 422, b"platform-422"),
        (API, "/api/v1/integrations/leads", {}, 422, b"platform-422"),
        (API, "/api/v1/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, 401, b"operational-401"),
        (API, "/api/v1/ingest/whatsapp/inventory", None, 401, b"operational-401"),
        (API, "/api/v1/webhooks/resend", {}, 503, b"WEBHOOK_NOT_CONFIGURED"),
        # Auth looks for the file; it is not there.
        (CRM, "/media/profiles/1/missing.webp", None, 404, b""),
        # KronIAM refuses other pages under this host until it is its public address (F2-02).
        (IDENTITY, "/health/live", None, 200, b"ok"),
    ):
        response, body = gateway.request(host, path, "GET" if payload is None else "POST", payload)
        found = (host, path, response.status, body[:200])
        assert response.status == status and marker in body and not answered_by_gateway(body), found
        assert len(response.headers.get_all("Strict-Transport-Security", [])) == 1, found
        # The content policy blocks inline handlers: a stylesheet that needs one never loads.
        assert b" onload=" not in body, found


def check_closed(gateway):
    """What the table does not list never leaves the gateway, however it is written."""
    everywhere = ("/internal/metrics", "/docs", "/openapi.json")
    paths = {
        LANDING: (*everywhere, "/product/api/v1/contact/messages/dsar/", "/product/api/v1/tenants/"),
        CRM: (
            *everywhere, "/bff/session", "/auth/admin/login/", "/auth/api/schema/", "/auth/readyz/", "/operational/readyz",
            "/operational/internal/metrics", "/operational/openapi.json", "/agent/internal/metrics",
            "/operational/api/v1/ingest/whatsapp/inventory", "/operational/api/v1/public/webhooks/meta/whatsapp",
            "/operational/api/v1/../../internal/metrics", "/operational/api/v1/%2e%2e/%2e%2e/internal/metrics",
            "/operational/api/v1/..%2f..%2finternal/metrics", "/operational//internal/metrics",
            f"/agent/api/v1/agent/internal/tenants/{MISSING}/messages", f"/agent/api/v1/agent//internal/tenants/{MISSING}/messages",
            f"/agent/api/v1/agent/%69nternal/tenants/{MISSING}/messages", f"/agent/api/v1/agent%2Finternal%2Fwhatsapp/{MISSING}",
        ),
        API: (
            *everywhere, "/", "/healthz", "/readyz", "/api/v1/leads", "/api/v1/forms", "/api/v1/emails/send", "/api/v1/voice/calls",
            "/api/v1/integrations/webhook-routes", "/api/v1/public/../leads", "/api/v1/public/%2e%2e/leads", "/api/v1/public%2f..%2fleads",
            f"/api/v1/agent/internal/tenants/{MISSING}/messages",
        ),
        IDENTITY: everywhere,
        "unknown.example": ("/", "/login", "/api/v1/mcp"),
    }
    for host, listed in paths.items():
        for path in listed:
            response, body = gateway.request(host, path)
            assert response.status == 404 and answered_by_gateway(body), (host, path, response.status, body[:200])
    for header in ("X-Baileys-Token", "X-KronFlow-Tenant", "X-Flowkron-Tenant"):
        response, body = gateway.request(API, "/api/v1/ingest/whatsapp/runtime-ready", headers={header: "1"})
        assert response.status == 403 and answered_by_gateway(body), (header, response.status)


def check_contact(gateway):
    origin = gateway.origin(LANDING).removesuffix(":443")
    response, body = gateway.request(LANDING, "/product/api/v1/contact/csrf/")
    cookie = response.headers["Set-Cookie"].split(";")[0]
    token = json.loads(body)["data"]["csrfToken"]
    form = {"name": "Persona de prueba", "email": "gateway-test@example.com", "message": "Este mensaje comprueba el gateway.", "accept_terms": True}
    headers = {"Origin": origin, "Referer": origin + "/", "Cookie": cookie, "X-CSRFToken": token}
    assert gateway.json(LANDING, "/product/api/v1/contact/messages/", "POST", form, headers)["id"]


def check_attachment(gateway, headers):
    """10 MB, the largest file Operational accepts, goes up and comes back intact. A larger body stops here."""
    person = {"request_id": str(uuid.uuid4()), "full_name": "Contacto del gateway"}
    contact = gateway.json(CRM, "/operational/api/v1/contacts", "POST", person, headers)["contact"]["id"]
    content = secrets.token_bytes(10 * 1024 * 1024)
    boundary = secrets.token_hex(16)
    fields = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in (("resource_type", "contact"), ("resource_id", contact))
    )
    file = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="prueba.txt"\r\nContent-Type: text/plain\r\n\r\n'
    form = {**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"}
    upload = "/operational/api/v1/attachments/upload"
    stored = gateway.json(CRM, upload, "POST", (fields + file).encode() + content + f"\r\n--{boundary}--\r\n".encode(), form)["id"]
    response, body = gateway.request(
        CRM, f"/operational/api/v1/attachments/{stored}/download?resource_type=contact&resource_id={contact}", headers=headers
    )
    assert response.status == 200 and body == content, (response.status, len(body))
    response, body = gateway.request(CRM, upload, "POST", headers={**form, "Content-Length": str(12 * 1024 * 1024)})
    assert response.status == 413 and answered_by_gateway(body), response.status


def check_voice(gateway, headers):
    """A media stream over WebSocket. Returns the credential, which travels in the query."""
    credential = {"name": "Gateway", "scopes": ["mcp:invoke"]}
    key = gateway.json(CRM, "/operational/api/v1/integrations/credentials", "POST", credential, headers)["api_key"]
    call = {"external_call_id": f"smoke-{secrets.token_hex(6)}", "from_number": "+10000000001", "to_number": "+10000000002"}
    call_id = gateway.json(CRM, "/operational/api/v1/voice/calls", "POST", call, headers)["id"]
    with gateway.connect(API) as stream:
        nonce = base64.b64encode(secrets.token_bytes(16)).decode()
        stream.sendall(
            f"GET /api/v1/voice/media-stream/{call_id}?api_key={key} HTTP/1.1\r\nHost: {API}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {nonce}\r\n\r\n".encode()
        )
        reader = stream.makefile("rb")
        assert b" 101 " in reader.readline(), "The WebSocket was not opened"
        while reader.readline().strip():
            pass
        text = b'{"event":"start","streamSid":"smoke"}'
        mask = secrets.token_bytes(4)
        stream.sendall(struct.pack("!BB", 0x81, 0x80 | len(text)) + mask + bytes(byte ^ mask[i % 4] for i, byte in enumerate(text)))
        _, length = struct.unpack("!BB", reader.read(2))
        assert json.loads(reader.read(length)) == {"event": "connected", "call_id": call_id, "streamSid": "smoke"}
    return key


def check_avatar(gateway, headers):
    """The picture comes back from the entry in use, whatever address the database keeps."""
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    boundary = secrets.token_hex(16)
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'
    form = {**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"}
    gateway.json(CRM, "/auth/api/v1/auth/profile/avatar/", "POST", head.encode() + png + f"\r\n--{boundary}--\r\n".encode(), form)
    # What an installation from before the gateway has stored.
    script = """
from apps.accounts.models import UserProfile
for profile in UserProfile.objects.exclude(avatar_url=""):
    profile.avatar_url = "http://localhost:8000/media/" + profile.avatar_url.split("/media/")[1]
    profile.save(update_fields=["avatar_url"])
"""
    gateway.docker("exec", "-T", "auth", "python", "manage.py", "shell", "-c", script)
    url = gateway.json(CRM, "/auth/api/v1/auth/me/", headers=headers)["user"]["profile"]["avatar_url"]
    assert url.startswith(gateway.origin(CRM) + "/media/profiles/"), url
    path = url.removeprefix(gateway.origin(CRM))
    response, body = gateway.request(CRM, path)
    assert response.status == 200 and body[8:12] == b"WEBP", response.status
    assert gateway.request(CRM, path, "DELETE")[0].status == 403


def check_bff(gateway, check_sign_in):
    """Off by default. One variable starts it and opens its route, and removing it closes both."""
    assert answered_by_gateway(gateway.request(CRM, "/bff/health")[1])
    os.environ.update(KRONIAM_ORGANIZATION="00000000-0000-4000-8000-000000000001", COMPOSE_PROFILES="bff")
    code = "smoke-code-that-must-not-be-logged"
    try:
        gateway.docker("up", "-d", "--wait", "--no-deps", "bff", "gateway")
        assert json.loads(gateway.wait(CRM, "/bff/health")) == {"status": "ok"}
        assert gateway.request(CRM, "/bff/session")[0].status == 204
        response, _ = gateway.request(CRM, "/bff/login")
        check_sign_in(gateway, response.headers["Location"])
        response, _ = gateway.request(CRM, f"/bff/callback?code={code}&state={code}")
        assert response.status == 303 and response.headers["Location"].startswith("/login?identity="), response.status
        response, _ = gateway.request(CRM, "/bff/api/operational/leads", headers={"Cookie": "__Host-kronflow_session=unknown"})
        assert response.status == 401, response.status
        # The whole life of a session, with the permissions that its Redis user really has.
        gateway.docker("exec", "-T", "bff", "python", "-c", """
import time
from redis import Redis
from app.main import Bff, Settings
from app.store import Store
settings = Settings()
redis = Redis.from_url(settings.redis_url.get_secret_value(), decode_responses=True)
store = Store(redis, settings.session_keys.get_secret_value().split(","), 60, 300)
store.put_login("smoke", {"a": 1}, 60)
assert store.take_login("smoke") == {"a": 1} and store.take_login("smoke") is None
session = store.load(store.create({"sub": "smoke"}, {"operational": {"t": 1}, "agent": {"t": 2}}))
owner = store.lock(session, "agent")
assert owner and store.lock(session, "agent") is None and store.touch(session)
assert store.save_tokens(session, "agent", owner, {"t": 3}) and store.save_tenant(session, 7)
store.unlock(session, "agent", owner)
session = store.reload(session)
assert session["agent"] == {"t": 3} and session["tenant"] == 7 and len(store.close(session, everywhere=True)) == 1
assert store.count("smoke", "a") == 1 and store.count("smoke", "b") == 1
# Operational answers with the credential of this pair: a person without a company, and nothing else.
assert Bff(settings, redis).context({"sub": "smoke", "since": time.time()}) == {"actor_id": None, "tenants": []}
""")
        assert code not in gateway.docker("logs", "gateway", "bff")
    finally:
        # Left running: the caller checks its networks. The next `up` without the variable closes the route.
        os.environ["COMPOSE_PROFILES"] = ""
    gateway.docker("up", "-d", "--wait", "--no-deps", "gateway")
    assert answered_by_gateway(gateway.request(CRM, "/bff/health")[1])


def check_recovery(gateway):
    """A service stops and comes back. The gateway answers meanwhile and is never restarted."""
    gateway.docker("stop", "landing")
    response, _ = gateway.request(LANDING, "/")
    assert response.status in (502, 504), response.status
    assert gateway.request(CRM, "/login")[0].status == 200
    gateway.docker("start", "landing")
    gateway.wait(LANDING, "/")


def check_logs(gateway, private):
    lines = gateway.docker("logs", "--no-log-prefix", "--no-color", "gateway")
    entries = [json.loads(line) for line in lines.splitlines() if line.startswith("{")]
    routes = {entry["route"] for entry in entries}
    assert routes >= {
        "landing", "landing_contact", "crm", "crm_media", "crm_auth", "crm_operational", "crm_agent", "identity", "none", "unknown_host",
        "api_public", "api_webhooks", "api_forms", "api_leads", "api_mcp", "api_ingest", "api_voice", "api_resend",
    }, routes
    assert any(entry["request_id"] for entry in entries)
    leaked = [name for name, value in private.items() if value in lines]
    assert not leaked, f"The gateway logs contain: {leaked}"


def check_gateway(gateway, headers):
    """`headers` are those of a signed-in person who can edit the CRM."""
    check_routes(gateway)
    check_closed(gateway)
    check_contact(gateway)
    for path in ("/auth/api/v1/auth/me/", "/operational/api/v1/leads", "/agent/api/v1/context/documents"):
        gateway.json(CRM, path, headers=headers)
    check_attachment(gateway, headers)
    check_avatar(gateway, headers)
    key = check_voice(gateway, headers)
    check_recovery(gateway)
    check_logs(gateway, {"a credential": key, "a session": headers["Authorization"], "a path": "/api/v1/", "a query": "api_key", "an address": "172."})
