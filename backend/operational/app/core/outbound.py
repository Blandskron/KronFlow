"""The only HTTP client for calls leaving Operational.

`request_external` is for destinations a tenant or a third party can influence: HTTPS only,
every resolved address must be public, and the connection goes to the address that was
checked, so a second DNS answer cannot redirect it. `request_internal` is for service URLs
that come from deployment configuration.

Neither follows redirects nor reads proxy variables. `timeout` bounds the whole exchange after
DNS, not each read, and the response body is bounded.
"""

from dataclasses import dataclass, field
import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from typing import Any
from urllib.parse import quote, urlsplit

from app.core.json_logs import trace_headers

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
_LOCAL_NAMES = ("localhost", "localdomain", "local", "internal")
# IPv6 ranges that carry an IPv4 destination inside: NAT64, IPv4-compatible.
_EMBEDDED_IPV4 = tuple(ipaddress.ip_network(net) for net in ("64:ff9b::/96", "::/96"))
_CLIENT_HEADERS = {"host", "content-length", "transfer-encoding", "connection"}


class OutboundError(Exception):
    """The exchange did not complete. The remote side may have received the request."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class OutboundBlocked(OutboundError):
    """Refused before opening a connection."""


@dataclass(frozen=True)
class OutboundResponse:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self) -> Any:
        """Parsed body, or None when it is empty, truncated or not JSON."""
        if self.truncated or not self.body.strip():
            return None
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):
            return None


def is_public_address(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if ip.version == 6:
        embedded = [ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())]
        embedded += [ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF) for net in _EMBEDDED_IPV4 if ip in net]
        embedded = [item for item in embedded if item is not None]
        if embedded:
            return all(is_public_address(str(item)) for item in embedded)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def check_external_url(url: str) -> tuple[str, int, str]:
    """Return (host, port, request target). Checks the URL text only: no DNS."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").rstrip(".")
        port = parts.port or 443
        if ":" not in host:
            host = host.encode("idna").decode("ascii").lower()
    except ValueError:
        raise OutboundBlocked("outbound_invalid_url") from None
    if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None:
        raise OutboundBlocked("outbound_invalid_url")
    if host.rsplit(".", 1)[-1] in _LOCAL_NAMES:
        raise OutboundBlocked("outbound_destination_not_allowed")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not is_public_address(host):
            raise OutboundBlocked("outbound_destination_not_allowed")
    return host, port, _target(parts)


def resolve_public(host: str, port: int) -> list[str]:
    """Every address of `host`. One that is not public blocks the destination."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise OutboundBlocked("outbound_destination_unresolved") from None
    addresses = list(dict.fromkeys(info[4][0] for info in found))
    if not addresses:
        raise OutboundBlocked("outbound_destination_unresolved")
    if not all(is_public_address(address) for address in addresses):
        raise OutboundBlocked("outbound_destination_not_allowed")
    return addresses


def request_external(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: Any = None,
    timeout: float = 15.0,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> OutboundResponse:
    host, port, target = check_external_url(url)
    addresses = resolve_public(host, port)
    connection = http.client.HTTPSConnection(host, port, context=ssl.create_default_context())
    return _exchange(connection, addresses, method, target, headers, payload, timeout, max_bytes)


def request_internal(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: Any = None,
    timeout: float = 15.0,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> OutboundResponse:
    """`url` must be built from settings, never from tenant data."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise OutboundBlocked("outbound_invalid_url") from None
    if parts.scheme not in {"http", "https"} or not host:
        raise OutboundBlocked("outbound_invalid_url")
    if parts.scheme == "https":
        connection = http.client.HTTPSConnection(host, port, context=ssl.create_default_context())
    else:
        connection = http.client.HTTPConnection(host, port)
    return _exchange(connection, [host], method, _target(parts), {**trace_headers(), **(headers or {})}, payload, timeout, max_bytes)


def _target(parts) -> str:
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")
    return f"{path}?{quote(parts.query, safe='/%:@!$&()*+,;=~?')}" if parts.query else path


def _connect(connection, addresses: list[str], deadline: float) -> None:
    """Open the socket to a checked address, keeping the host name for TLS and `Host`."""
    failure: OSError = TimeoutError()
    for address in addresses:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            sock = socket.create_connection((address, connection.port), timeout=remaining)
        except OSError as exc:
            failure = exc
            continue
        connection.sock = sock
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return
    raise failure


def _exchange(connection, addresses, method, target, headers, payload, timeout, max_bytes) -> OutboundResponse:
    sent_headers = {"User-Agent": "KronFlow", "Connection": "close"}
    data = None
    if payload is not None:
        data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        sent_headers["Content-Type"] = "application/json"
    sent_headers.update({k: v for k, v in (headers or {}).items() if k.lower() not in _CLIENT_HEADERS})

    deadline = time.monotonic() + timeout
    expired = threading.Event()
    watchdog = None
    try:
        _connect(connection, addresses, deadline)
        raw = connection.sock

        def abort():
            # Per-read timeouts never fire against a peer that sends one byte at a time.
            expired.set()
            try:
                socket.socket.shutdown(raw, socket.SHUT_RDWR)
            except OSError:
                pass

        if isinstance(connection, http.client.HTTPSConnection):
            raw = connection.sock = connection._context.wrap_socket(
                raw, server_hostname=connection.host, do_handshake_on_connect=False
            )
        watchdog = threading.Timer(max(0.0, deadline - time.monotonic()), abort)
        watchdog.daemon = True
        watchdog.start()
        if isinstance(raw, ssl.SSLSocket):
            raw.do_handshake()

        connection.request(method.upper(), target, body=data, headers=sent_headers)
        # The response owns the socket after "Connection: close"; the block releases it.
        with connection.getresponse() as response:
            body = response.read(max_bytes + 1)
        if expired.is_set():
            raise TimeoutError
        return OutboundResponse(
            status=response.status,
            headers=dict(response.headers.items()),
            body=body[:max_bytes],
            truncated=len(body) > max_bytes,
        )
    except (OSError, ValueError, http.client.HTTPException) as exc:
        if expired.is_set() or isinstance(exc, TimeoutError):
            raise OutboundError("outbound_timeout") from None
        if isinstance(exc, ssl.SSLError):
            raise OutboundError("outbound_tls_failed") from None
        raise OutboundError("outbound_network_error") from None
    finally:
        if watchdog is not None:
            watchdog.cancel()
        connection.close()
