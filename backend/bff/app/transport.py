"""HTTP client for the few addresses fixed by configuration: no redirects and no proxies.

Taken from `external_identity.py` of Operational, whose contract test compares both.
"""

import http.client
import urllib.request

MAX_RESPONSE_BYTES = 262_144
TRANSPORT_ERRORS = (OSError, ValueError, http.client.HTTPException)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def is_opaque(token: str) -> bool:
    """Auth issues three-part JWTs and KronIAM issues opaque access tokens."""
    return "." not in token
