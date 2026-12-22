"""Temporary DRF compatibility boundary for a small, explicitly enrolled installation."""

import hashlib
import json
import logging
from contextvars import ContextVar
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.db import connection, transaction
from django.http import JsonResponse

from apps.sessions.revocation import revoke_user_tokens

from .admin_export import snapshot

logger = logging.getLogger(__name__)
access_context = ContextVar("product_administration", default=None)


class Unavailable(Exception):
    pass


def pilot_url():
    url = settings.ADMIN_PILOT_URL.rstrip("/")
    token = settings.ADMIN_PILOT_INTERNAL_TOKEN
    parsed = urlsplit(url)
    if (
        not token
        or not parsed.hostname
        or parsed.username
        or parsed.query
        or parsed.fragment
        or (
            parsed.scheme != "https"
            and not (
                parsed.scheme == "http"
                and parsed.hostname in {"127.0.0.1", "localhost"}
            )
        )
        or settings.SIMPLE_JWT["ISSUER"] != "kronflow-auth"
    ):
        raise Unavailable
    return url


def remote(action, **body):
    url = pilot_url()
    token = settings.ADMIN_PILOT_INTERNAL_TOKEN
    try:
        result = requests.post(
            f"{url}/internal/admin/v1/{action}",
            json=body,
            headers={"X-Internal-Token": token},
            timeout=(2, 10),
            allow_redirects=False,
        )
        if result.status_code != 200:
            raise Unavailable
        state = result.json()
        if state["mode"] not in {"auth", "product", "frozen_auth", "frozen_product"}:
            raise Unavailable
        return state
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise Unavailable from None


def lock():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(127001, 12)")
            cursor.execute("SET LOCAL kronflow.admin_facade = 'enabled'")


def checksum(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def local_access():
    from apps.rbac.services import permissions_for_membership, roles_for_membership

    from .entitlements import subscription_summary
    from .models import Tenant, TenantMembership

    members = {}
    for m in TenantMembership.objects.select_related("tenant", "user"):
        active = m.status == "active" and m.user.is_active
        members[str(m.pk)] = {
            "tenant_id": m.tenant_id,
            "user_id": m.user_id,
            "roles": sorted(roles_for_membership(m)) if active else [],
            "permissions": sorted(permissions_for_membership(m)) if active else [],
        }
    return {
        "members": members,
        "plans": {str(t.pk): subscription_summary(t) for t in Tenant.objects.all()},
    }


def current(doc):
    state = remote("status")
    if state["pending"]:
        state = remote("settle", revision=state["revision"], snapshot=doc)
    return state


def matches(state, doc):
    return state["digest"] == checksum(doc) and state["access"] == local_access()


def invalidate(old, new):
    for key, member in old["members"].items():
        updated = new["members"].get(key)
        removed = (
            not updated
            or set(member["roles"]) - set(updated["roles"])
            or set(member["permissions"]) - set(updated["permissions"])
        )
        if removed and not revoke_user_tokens(member["user_id"]):
            raise Unavailable


class AdminFacade:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            not settings.ADMIN_PILOT_URL
            or not request.path.startswith(("/api/v1/", "/admin/"))
            or request.path.startswith(("/api/v1/contact/", "/api/v1/sessions/"))
            or request.path in {"/api/v1/auth/logout/", "/api/v1/auth/logout-all/"}
        ):
            return self.get_response(request)
        try:
            with transaction.atomic():
                lock()
                before = snapshot()
                state = current(before)
                frozen = state["mode"].startswith("frozen_")
                if frozen and request.method not in {"GET", "HEAD", "OPTIONS"}:
                    raise Unavailable
                parity = matches(state, before)
                if state["mode"] in {"auth", "frozen_auth"}:
                    if not parity:
                        logger.warning(
                            "admin_shadow parity=mismatch revision=%s",
                            state["revision"],
                        )
                    response = self.get_response(request)
                    if (
                        frozen
                        and not transaction.get_rollback()
                        and snapshot() != before
                    ):
                        raise Unavailable
                    return response
                if not parity:
                    raise Unavailable
                from .admin_fence import armed

                if connection.vendor != "postgresql" or not armed():
                    raise Unavailable
                token = access_context.set(state["access"])
                try:
                    result = self.get_response(request)
                finally:
                    access_context.reset(token)
                if transaction.get_rollback():
                    return result
                after = snapshot()
                if before != after:
                    if frozen:
                        raise Unavailable
                    if result.status_code >= 400:
                        transaction.set_rollback(True)
                        return result
                    prepare_changes(state, after)
                return result
        except Unavailable:
            return JsonResponse(
                {
                    "code": "ADMIN_UNAVAILABLE",
                    "message": "Administración no disponible.",
                },
                status=503,
            )


def prepare_changes(state, after):
    desired = local_access()
    invalidate(state["access"], desired)
    prepared = remote(
        "prepare", revision=state["revision"], snapshot=after
    )
    if prepared["access"] != desired or prepared["digest"] != checksum(
        after
    ):
        raise Unavailable
    transaction.on_commit(lambda: confirm(prepared, after))


def confirm(prepared, after):
    """Settle right after the local commit: external actors may never send Auth another request."""
    try:
        remote("settle", revision=prepared["revision"], snapshot=after)
    except Unavailable:
        # Still pending, or already settled by a concurrent request. current() resolves both.
        logger.warning("admin_settle outcome=deferred")
