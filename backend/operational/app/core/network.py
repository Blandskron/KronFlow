"""Client address, used by the limits of anonymous and ingest routes. Same rule as Auth.

Anyone can write ``X-Forwarded-For``. Only the right-most ``TRUSTED_PROXY_COUNT`` hops count, and with
the default of ``0`` the header is ignored. Set it only when no client can reach this service directly.
"""

from ipaddress import ip_address

from starlette.requests import HTTPConnection

from app.core.config import get_settings


def client_address(connection: HTTPConnection) -> str:
    peer = connection.client.host if connection.client else "unknown"
    proxies = get_settings().trusted_proxy_count
    hops = [hop.strip() for value in connection.headers.getlist("x-forwarded-for") for hop in value.split(",") if hop.strip()]
    if proxies <= 0 or not hops:
        return peer
    try:
        return str(ip_address(hops[-min(proxies, len(hops))]))
    except ValueError:
        return peer
