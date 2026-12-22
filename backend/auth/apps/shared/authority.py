"""Pilot control: which provider may authorize an actor.

Disabled by default, when Auth is the only authority and nothing here makes a request.
When enforced, a denial, a timeout or an unexpected answer all block the actor.
"""

import logging

import requests
from django.conf import settings
from django.contrib.auth.backends import ModelBackend

logger = logging.getLogger(__name__)


def auth_allowed(user_id, issued_at=None) -> bool:
    """`issued_at` is the token's iat, or None when Auth is about to issue or reset."""
    if not settings.IDENTITY_AUTHORITY_ENFORCED:
        return True
    from apps.tenants.admin_facade import Unavailable, pilot_url

    try:
        response = requests.post(
            pilot_url() + "/internal/identity/v1/auth",
            json={"actor_id": int(user_id), "issued_at": None if issued_at is None else float(issued_at)},
            headers={"X-Internal-Token": settings.ADMIN_PILOT_INTERNAL_TOKEN},
            timeout=(2, 5),
            allow_redirects=False,
        )
        if response.status_code == 200 and response.json() == {"authority": "auth"}:
            return True
        outcome = "denied" if response.status_code == 403 else "unavailable"
    except (Unavailable, requests.RequestException, TypeError, ValueError):
        outcome = "unavailable"
    logger.warning("identity_authority outcome=%s", outcome)
    return False


class AuthorityModelBackend(ModelBackend):
    """Applies the same control to Django sessions, which carry no JWT."""

    def get_user(self, user_id):
        user = super().get_user(user_id)
        return user if user is not None and auth_allowed(user.pk) else None
