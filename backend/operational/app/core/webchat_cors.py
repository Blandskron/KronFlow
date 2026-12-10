"""CORS for the embeddable public webchat.

Widgets run on customer sites that are not in the dashboard's CORS allowlist. Each widget
owns its own ``allowed_origins``, which the endpoints enforce (403 for any other Origin), so
this layer only lets browsers reach them: it reflects the Origin without credentials and is
limited to the webchat prefix, keeping the rest of the API behind the global allowlist.
"""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response

WEBCHAT_PREFIX = "/api/v1/public/webchat/"
ALLOWED_METHODS = "GET, POST, OPTIONS"
ALLOWED_HEADERS = "Content-Type, X-Webchat-Session, X-Request-ID"
EXPOSED_HEADERS = "X-Request-ID"


class PublicWebchatCorsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(WEBCHAT_PREFIX):
            return await self.app(scope, receive, send)
        origin = Headers(scope=scope).get("origin")
        if not origin:
            return await self.app(scope, receive, send)

        if scope["method"] == "OPTIONS":
            response = Response(status_code=204, headers=_cors_headers(origin) | {
                "Access-Control-Allow-Methods": ALLOWED_METHODS,
                "Access-Control-Allow-Headers": ALLOWED_HEADERS,
                "Access-Control-Max-Age": "600",
            })
            return await response(scope, receive, send)

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # The dashboard CORS layer adds this to every response; with a reflected
                # Origin it would let any site send credentialed requests.
                if "access-control-allow-credentials" in headers:
                    del headers["access-control-allow-credentials"]
                for key, value in _cors_headers(origin).items():
                    headers[key] = value
            await send(message)

        return await self.app(scope, receive, send_with_cors)


def _cors_headers(origin: str) -> dict[str, str]:
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Expose-Headers": EXPOSED_HEADERS,
        "Vary": "Origin",
    }
