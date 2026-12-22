"""Compatibility client for product-owned contact records."""

from uuid import UUID, uuid4

import requests
from django.conf import settings
from rest_framework.exceptions import APIException, ValidationError

from apps.shared.middleware import trace_headers


class Unavailable(APIException):
    status_code = 503
    default_detail = "Contacto temporalmente no disponible."


def remote(action, **data):
    if not settings.CONTACT_INTERNAL_TOKEN or not settings.OPERATIONAL_INTERNAL_TOKEN:
        raise Unavailable
    url = settings.OPERATIONAL_SERVICE_URL.rstrip("/")
    try:
        result = requests.post(
            f"{url}/internal/landing/{action}",
            json=data,
            headers={
                **trace_headers(),
                "X-Internal-Token": settings.OPERATIONAL_INTERNAL_TOKEN,
                "X-Contact-Token": settings.CONTACT_INTERNAL_TOKEN,
            },
            timeout=20,
            allow_redirects=False,
        )
        if result.status_code == 409 and action == "submit":
            raise ValidationError("Identificador de envío en conflicto.")
        if result.status_code == 200:
            body = result.json()
            if (
                isinstance(body, dict)
                and body.get("success") is True
                and isinstance(body.get("data"), dict)
            ):
                return body["data"]
    except (requests.RequestException, ValueError):
        pass
    raise Unavailable


def product():
    if settings.CONTACT_MODE not in {"auth", "product"}:
        raise Unavailable
    return settings.CONTACT_MODE == "product"


def submit(request, form):
    supplied = request.data.get("submission_id")
    try:
        key = uuid4() if supplied is None else UUID(str(supplied))
    except ValueError:
        raise ValidationError("Identificador de envío inválido.") from None
    receipt = remote("submit", key=str(key), form=form)
    return {"id": receipt["id"], "created_at": receipt["created_at"]}
