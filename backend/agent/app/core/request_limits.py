from starlette.responses import JSONResponse

from app.core.config import get_settings


# Agent turns, rules and setup messages are small JSON documents; only context uploads are large.
JSON_BODY_LIMIT = 1_048_576


def body_limit(path: str) -> int | None:
    if path.startswith("/api/v1/context/"):
        return get_settings().max_upload_bytes + 65_536
    if path.startswith("/api/v1/"):
        return JSON_BODY_LIMIT
    return None


class ContextBodyLimitMiddleware:
    """Bound request bodies before parsing (multipart included), even when sent chunked."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        limit = body_limit(scope["path"])
        if limit is None:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await JSONResponse({"detail": "Request body exceeds the size limit"}, status_code=413)(scope, receive, send)
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)
