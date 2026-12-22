"""Compatibility transport. Authorization stays at the Django boundary."""

from uuid import uuid4

import requests
from django.conf import settings

from apps.shared.middleware import current_request, trace_headers


def command(tenant_id, operation, *, key=None, **fields):
    url = f"{settings.OPERATIONAL_SERVICE_URL.rstrip('/')}/internal/tenants/{tenant_id}/lifecycle"
    headers = {**trace_headers(), "X-Internal-Token": settings.OPERATIONAL_INTERNAL_TOKEN}
    if operation == "session":
        response = requests.get(
            f"{url}/session", headers=headers, timeout=12, allow_redirects=False
        )
    else:
        request = current_request()
        supplied = request.headers.get("Idempotency-Key") if request else None
        headers["Idempotency-Key"] = key or supplied or str(uuid4())
        if operation == "purge":
            if not settings.TENANT_LIFECYCLE_PURGE_TOKEN:
                raise requests.RequestException("Purge authorization missing")
            headers["X-Purge-Authorization"] = settings.TENANT_LIFECYCLE_PURGE_TOKEN
        response = requests.post(
            url,
            headers=headers,
            json={"operation": operation, **fields},
            timeout=30,
            allow_redirects=False,
        )
    if response.status_code != 200:
        raise requests.HTTPError("Lifecycle command rejected", response=response)
    body = response.json()
    if isinstance(body, dict) and body.get("success") is True:
        body = body.get("data")
    if not isinstance(body, dict) or not body or body.get("success") is False:
        raise requests.RequestException("Invalid lifecycle response")
    return body
