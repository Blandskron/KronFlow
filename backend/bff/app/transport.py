"""HTTP client for the few addresses fixed by configuration: no redirects and no proxies.

Taken from `external_identity.py` of Operational, whose contract test compares both.
"""

import http.client
import re
import urllib.request
from urllib.parse import urlsplit

MAX_RESPONSE_BYTES = 262_144
TRANSPORT_ERRORS = (OSError, ValueError, http.client.HTTPException)
_PRIVATE_HOST = re.compile(r"[a-z][a-z0-9-]*")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def is_trusted_address(value: str, private_hosts: str = "") -> bool:
    """HTTPS, or HTTP on this machine or to a name that the operator listed for a private network."""
    url = urlsplit(value)
    if not url.hostname or url.username or url.query or url.fragment:
        return False
    # Never an IP address nor a name with a domain: those could leave the private network.
    listed = _PRIVATE_HOST.fullmatch(url.hostname) and url.hostname in private_hosts.split(",")
    return url.scheme == "https" or url.scheme == "http" and (url.hostname in {"localhost", "127.0.0.1"} or bool(listed))


def is_opaque(token: str) -> bool:
    """Auth issues three-part JWTs and KronIAM issues opaque access tokens."""
    return "." not in token
