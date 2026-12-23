"""One outbound policy for worker, connectors, MCP clients and webchat (ARCHITECTURE.md, A-01)."""

import ast
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import HTTPException

from app.core import outbound
from app.core.config import Settings
from app.core.outbound import OutboundBlocked, OutboundError, OutboundResponse
from app.services import connectors_service, mcp_client_service
from app.services.outbox_dispatcher import StdlibOutboxTransport
from app.services.post_v1_service import _validate_webhook_url

APP = Path(__file__).resolve().parents[1] / "app"
HOST = "hooks.partner.example"
PUBLIC = "93.184.215.14"


def _answers(*addresses):
    return lambda host, port, **_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in addresses]


def _certificate(directory):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    path = Path(directory) / "server.pem"
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        + cert.public_bytes(serialization.Encoding.PEM)
    )
    return path, cert.public_bytes(serialization.Encoding.PEM).decode()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.command, self.path, dict(self.headers.items()), body))
        status, headers, reply = {
            "/redirect": (302, {"Location": "https://169.254.169.254/latest"}, b""),
            "/text": (200, {}, b"ok"),
            "/large": (200, {}, b"x" * 4096),
            "/error": (503, {"Retry-After": "7"}, b'{"error":"busy"}'),
        }.get(self.path.partition("?")[0], (200, {}, b'{"ok":true}'))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if self.path == "/slow":
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass
            return
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    do_GET = do_POST = _answer


class _Server(ThreadingHTTPServer):
    def handle_error(self, *_):
        pass  # rejected handshakes and aborted reads are expected


class OutboundPolicyTests(unittest.TestCase):
    def test_disallowed_destinations(self):
        for url in (
            "http://hooks.partner.example/in", "ftp://hooks.partner.example", "https://", "not a url",
            "https://user:pass@hooks.partner.example/", "https://hooks.partner.example:bad/",
        ):
            with self.subTest(url=url), self.assertRaises(OutboundBlocked) as caught:
                outbound.check_external_url(url)
            self.assertEqual(caught.exception.code, "outbound_invalid_url")
        for host in (
            "localhost", "localhost.", "LOCALHOST", "app.localhost", "db.local", "metadata.google.internal",
            "127.0.0.1", "10.0.0.8", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
            "224.0.0.1", "[::1]", "[::]", "[fe80::1]", "[fd00::1]", "[::ffff:127.0.0.1]", "[::ffff:10.0.0.1]",
            "[64:ff9b::7f00:1]", "[2002:7f00:1::]",
        ):
            with self.subTest(host=host):
                with self.assertRaises(OutboundBlocked) as caught:
                    outbound.check_external_url(f"https://{host}/x")
                self.assertEqual(caught.exception.code, "outbound_destination_not_allowed")
                with self.assertRaises(HTTPException) as rejected:
                    _validate_webhook_url(f"https://{host}/x")
                self.assertEqual(rejected.exception.status_code, 422)

    def test_allowed_destinations_keep_host_port_and_target(self):
        for url, expected in (
            ("https://hooks.partner.example", (HOST, 443, "/")),
            ("https://Hooks.Partner.example:8443/a%20b?x=1&y=%2F#f", (HOST, 8443, "/a%20b?x=1&y=%2F")),
            ("https://[2606:4700:4700::1111]/", ("2606:4700:4700::1111", 443, "/")),
            ("https://niño.example/", ("xn--nio-8ma.example", 443, "/")),
        ):
            with self.subTest(url=url):
                self.assertEqual(outbound.check_external_url(url), expected)

    def test_one_private_answer_blocks_the_destination(self):
        for addresses in (("10.0.0.5",), (PUBLIC, "127.0.0.1"), ("100.64.0.1",), ()):
            with self.subTest(addresses=addresses), \
                    patch.object(outbound.socket, "getaddrinfo", _answers(*addresses)), \
                    patch.object(outbound.socket, "create_connection") as connect, \
                    self.assertRaises(OutboundBlocked):
                outbound.request_external("GET", f"https://{HOST}/")
            connect.assert_not_called()

    def test_numeric_host_forms_are_resolved_and_blocked(self):
        with patch.object(outbound.socket, "getaddrinfo", _answers("127.0.0.1")):
            for host in ("2130706433", "0x7f.1", "127.1"):
                with self.subTest(host=host), self.assertRaises(OutboundBlocked):
                    outbound.request_external("GET", f"https://{host}/")


class OutboundExchangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        path, cls.ca = _certificate(cls.directory.name)
        cls.server = _Server(("127.0.0.1", 0), _Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(path)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True, do_handshake_on_connect=False)
        cls.server.seen = []
        cls.plain = _Server(("127.0.0.1", 0), _Handler)
        cls.plain.seen = []
        for server in (cls.server, cls.plain):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.server, cls.plain):
            server.shutdown()
            server.server_close()
        cls.directory.cleanup()

    def setUp(self):
        self.server.seen.clear()
        self.plain.seen.clear()
        self.dialled = []
        self.resolutions = []
        context = ssl.create_default_context

        def resolve(host, port, **_):
            self.resolutions.append(host)
            # A rebinding server: public the first time, loopback afterwards.
            return _answers(PUBLIC if len(self.resolutions) == 1 else "127.0.0.1")(host, port)

        def dial(address, timeout=None):
            self.dialled.append(address)
            sock = socket.socket()
            sock.settimeout(timeout)
            sock.connect(("127.0.0.1", self.server.server_port))
            return sock

        for target, name, value in (
            (outbound.socket, "getaddrinfo", resolve),
            (outbound.socket, "create_connection", dial),
            (outbound.ssl, "create_default_context", lambda: context(cadata=self.ca)),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_connects_to_the_checked_address_with_tls_for_the_host(self):
        res = outbound.request_external(
            "POST", f"https://{HOST}/in?a=1", headers={"X-Test": "1", "Host": "internal"}, payload={"ñ": 1}
        )
        self.assertEqual((res.status, res.json()), (200, {"ok": True}))
        self.assertEqual((self.dialled, self.resolutions), ([(PUBLIC, 443)], [HOST]))
        method, path, headers, body = self.server.seen[0]
        self.assertEqual((method, path, headers["Host"], headers["X-Test"]), ("POST", "/in?a=1", HOST, "1"))
        self.assertEqual(json.loads(body), {"ñ": 1})

    def test_certificate_must_match_the_host(self):
        with self.assertRaises(OutboundError) as caught:
            outbound.request_external("GET", "https://other.example/")
        self.assertEqual(caught.exception.code, "outbound_tls_failed")
        self.assertEqual(self.server.seen, [])

    def test_redirects_are_returned_not_followed(self):
        res = outbound.request_external("GET", f"https://{HOST}/redirect")
        self.assertEqual((res.status, len(self.dialled)), (302, 1))

    def test_large_and_slow_responses_are_bounded(self):
        res = outbound.request_external("GET", f"https://{HOST}/large", max_bytes=100)
        self.assertEqual((res.status, len(res.body), res.truncated, res.json()), (200, 100, True, None))
        self.resolutions.clear()
        started = time.monotonic()
        with self.assertRaises(OutboundError) as caught:
            outbound.request_external("GET", f"https://{HOST}/slow", timeout=0.6)
        self.assertEqual(caught.exception.code, "outbound_timeout")
        self.assertLess(time.monotonic() - started, 3)

    def test_webhook_delivery(self):
        transport = StdlibOutboxTransport(Settings(_env_file=None))

        def deliver(path):
            self.resolutions.clear()
            return transport.deliver_webhook(
                target_url=f"https://{HOST}{path}", event_id="e1", event_type="lead", signature="sha256=x", payload={}
            )

        # Receivers often answer plain text; the delivery still succeeded.
        self.assertEqual((deliver("/text").status_code, deliver("/text").error), (200, None))
        redirected = deliver("/redirect")
        self.assertEqual((redirected.error, redirected.definitely_not_sent), ("http_302", True))
        busy = deliver("/error")
        self.assertEqual((busy.status_code, busy.error, busy.definitely_not_sent), (503, "http_503", False))
        self.assertEqual(self.server.seen[0][2]["X-KronFlow-Event-Id"], "e1")
        self.resolutions[:] = [HOST]
        blocked = transport.deliver_webhook(
            target_url=f"https://{HOST}/", event_id="e", event_type="t", signature="s", payload={}
        )
        self.assertEqual((blocked.error, blocked.definitely_not_sent), ("outbound_destination_not_allowed", True))

    def test_connector_and_mcp_transports(self):
        def connector(path):
            self.resolutions.clear()
            return connectors_service._default_http_transport("GET", f"https://{HOST}{path}", {}, None)

        def mcp(path):
            self.resolutions.clear()
            return mcp_client_service._default_jsonrpc_transport(f"https://{HOST}{path}", {}, {"id": "1"})

        self.assertEqual((connector("/")[0], connector("/")[2], mcp("/")), (200, {"ok": True}, {"ok": True}))
        status, headers, body = connector("/error")
        self.assertEqual((status, headers["Retry-After"], body), (503, "7", {"error": "busy"}))
        self.assertEqual(connector("/redirect")[0], 302)
        for call, path in ((connector, "/text"), (mcp, "/text"), (mcp, "/redirect"), (mcp, "/error")):
            with self.subTest(call=call.__name__, path=path), self.assertRaises(HTTPException) as caught:
                call(path)
            self.assertEqual(caught.exception.status_code, 502)
        for call in (connectors_service._default_http_transport, mcp_client_service._default_jsonrpc_transport):
            self.resolutions[:] = [HOST]  # next answer is loopback
            args = ("GET", f"https://{HOST}/", {}, None) if call is connectors_service._default_http_transport \
                else (f"https://{HOST}/", {}, {})
            before = len(self.server.seen)
            with self.assertRaises(HTTPException) as caught:
                call(*args)
            self.assertIn("outbound_destination_not_allowed", caught.exception.detail)
            self.assertEqual(len(self.server.seen), before)


class OutboundInternalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = _Server(("127.0.0.1", 0), _Handler)
        cls.server.seen = []
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_configured_services_are_reachable_without_proxy_or_redirects(self):
        with patch.dict("os.environ", {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}):
            self.assertEqual(outbound.request_internal("POST", f"{self.url}/x", payload={}).json(), {"ok": True})
        self.assertEqual(outbound.request_internal("GET", f"{self.url}/redirect").status, 302)

    def test_failures_have_codes_without_addresses(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        with self.assertRaises(OutboundError) as caught:
            outbound.request_internal("GET", f"http://127.0.0.1:{port}/", timeout=3)
        self.assertNotIsInstance(caught.exception, OutboundBlocked)
        self.assertIn(str(caught.exception), {"outbound_network_error", "outbound_timeout"})
        with self.assertRaises(OutboundBlocked):
            outbound.request_internal("GET", "file:///etc/hosts")

    def test_json_never_raises(self):
        for body in (b"", b"ok", b"\xff\xfe", b"[" * 200_000):
            self.assertIsNone(OutboundResponse(200, body=body).json())


class OutboundUsageTests(unittest.TestCase):
    """New code must use app.core.outbound. These call only URLs fixed by configuration."""

    ALLOWED = {
        "core/outbound.py",
        "core/external_identity.py",  # KronIAM and context; kept identical to backend/agent
        "identity_bff.py",
        "services/bff_oidc.py",
        "services/tenant_lifecycle.py",  # Baileys session control
    }
    CLIENTS = ("urllib.request", "http.client", "socket", "httpx", "requests", "aiohttp", "urllib3", "smtplib")

    def test_no_other_module_opens_connections(self):
        found = set()
        for path in APP.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
                if any(name == client or name.startswith(f"{client}.") for name in names for client in self.CLIENTS):
                    found.add(path.relative_to(APP).as_posix())
        self.assertEqual(found, self.ALLOWED)


if __name__ == "__main__":
    unittest.main()
