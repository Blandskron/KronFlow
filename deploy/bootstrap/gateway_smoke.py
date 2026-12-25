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
        (CRM, "/bff/health", None, 200, b"ok"),
        (CRM, "/bff/api/operational/leads", None, 401, b"SESSION"),
        # These paths exist in Operational only: any other service would answer 404.
        (API, f"/api/v1/public/webchat/{MISSING}/messages", {}, 422, b"platform-422"),
        (API, "/api/v1/public/webhooks/commerce/shopify", {}, 422, b"platform-422"),
        (API, f"/api/v1/forms/{MISSING}/submissions", {}, 422, b"platform-422"),
        (API, "/api/v1/integrations/leads", {}, 422, b"platform-422"),
        (API, "/api/v1/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, 401, b"operational-401"),
        (API, "/api/v1/ingest/whatsapp/inventory", None, 401, b"operational-401"),
        (API, "/api/v1/webhooks/resend", {}, 503, b"WEBHOOK_NOT_CONFIGURED"),
        (CRM, "/media/missing.webp", None, 404, b"operational-404"),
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
            # The APIs have no address here since only the session backend talks to them.
            *everywhere, "/auth/api/v1/auth/login/", "/auth/admin/login/", "/operational/api/v1/leads", "/operational/internal/metrics",
            "/operational/api/v1/../../internal/metrics", "/operational/api/v1/%2e%2e/%2e%2e/internal/metrics", "/operational//internal/metrics",
            "/agent/api/v1/context/status", f"/agent/api/v1/agent/%69nternal/tenants/{MISSING}/messages",
            "/media/../internal/metrics", "/media/%2e%2e/internal/metrics", "/bff/../internal/metrics",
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


def multipart(field, filename, kind, content, **fields):
    boundary = secrets.token_hex(16)
    parts = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n' for name, value in fields.items())
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\nContent-Type: {kind}\r\n\r\n'
    return (parts + head).encode() + content + f"\r\n--{boundary}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


def check_attachment(person):
    """10 MB, the largest file Operational accepts, goes up and comes back intact. A larger body stops here."""
    attachments = "/bff/api/operational/attachments"
    contact = person.json("/bff/api/operational/contacts", "POST", {"request_id": str(uuid.uuid4()), "full_name": "Contacto del gateway"})["contact"]["id"]
    content = secrets.token_bytes(10 * 1024 * 1024)
    body, form = multipart("file", "prueba.txt", "text/plain", content, resource_type="contact", resource_id=contact)
    stored = person.json(attachments + "/upload", "POST", body, form)["id"]
    response, body = person.call(f"{attachments}/{stored}/download?resource_type=contact&resource_id={contact}")
    assert response.status == 200 and body == content, (response.status, len(body))
    response, body = person.call(attachments + "/upload", "POST", headers={**form, "Content-Length": str(13 * 1024 * 1024)})
    assert response.status == 413 and answered_by_gateway(body), response.status


def check_voice(gateway, person):
    """A media stream over WebSocket. Returns the credential, which travels in the query."""
    credential = {"name": "Gateway", "scopes": ["mcp:invoke"]}
    key = person.json("/bff/api/operational/integrations/credentials", "POST", credential)["api_key"]
    call = {"external_call_id": f"smoke-{secrets.token_hex(6)}", "from_number": "+10000000001", "to_number": "+10000000002"}
    call_id = person.json("/bff/api/operational/voice/calls", "POST", call)["id"]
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


def check_pictures(gateway, person):
    """The avatar of a person and the logo of a company: converted, public by their address and gone when removed."""
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    for owner, field in (("me/avatar", "avatar_url"), ("company/logo", "logo_url")):
        path = person.json("/bff/api/operational/" + owner, "PUT", *multipart("image", "a.png", "image/png", png))[field]
        response, body = gateway.request(CRM, path)
        assert response.status == 200 and body[8:12] == b"WEBP", (path, response.status)
        assert gateway.request(CRM, path, "DELETE")[0].status == 403
        person.json("/bff/api/operational/" + owner, "DELETE")
        assert gateway.request(CRM, path)[0].status == 404


def check_session_backend(gateway, check_sign_in):
    """Whoever has no session gets none, and its callback, which carries codes, is not logged."""
    code = "smoke-code-that-must-not-be-logged"
    assert gateway.request(CRM, "/bff/session")[0].status == 204
    response, _ = gateway.request(CRM, "/bff/login")
    check_sign_in(gateway, response.headers["Location"])
    response, _ = gateway.request(CRM, f"/bff/callback?code={code}&state={code}")
    assert response.status == 303 and response.headers["Location"].startswith("/login?identity="), response.status
    response, _ = gateway.request(CRM, "/bff/api/operational/leads", headers={"Cookie": "__Host-kronflow_session=unknown"})
    assert response.status == 401, response.status
    assert code not in gateway.docker("logs", "gateway", "bff")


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
        "landing", "landing_contact", "crm", "crm_media", "crm_bff", "identity", "none", "unknown_host",
        "api_public", "api_webhooks", "api_forms", "api_leads", "api_mcp", "api_ingest", "api_voice", "api_resend",
    }, routes
    assert any(entry["request_id"] for entry in entries)
    leaked = [name for name, value in private.items() if value in lines]
    assert not leaked, f"The gateway logs contain: {leaked}"


def check_gateway(gateway, person):
    """`person` is signed in and can edit the CRM."""
    check_routes(gateway)
    check_closed(gateway)
    check_contact(gateway)
    check_attachment(person)
    check_pictures(gateway, person)
    key = check_voice(gateway, person)
    check_recovery(gateway)
    session = person.jar[CRM]["__Host-kronflow_session"]
    check_logs(gateway, {"a credential": key, "a session": session, "a path": "/api/v1/", "a query": "api_key", "an address": "172."})
