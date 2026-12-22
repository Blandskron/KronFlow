"""Temporary DRF compatibility boundary for an explicitly enrolled installation.

Operational decides and Django keeps a projection. Each request sends only the rows it
changed, and asks only for the memberships it needs.
"""

import hashlib
import json
import logging
import uuid
from collections import defaultdict
from contextvars import ContextVar
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.http import JsonResponse
from rest_framework.exceptions import APIException

from apps.sessions.revocation import revoke_user_tokens
from apps.shared.middleware import trace_headers

from . import admin_fence
from .admin_export import snapshot

logger = logging.getLogger(__name__)
access_context = ContextVar("product_administration", default=None)


ATTEMPTS = 5
REQUEST_ACTIONS = {"status", "lookup", "change", "settle"}


class Unavailable(APIException):
    status_code = 503
    default_detail = "Administración no disponible."
    default_code = "ADMIN_UNAVAILABLE"


class Pending(Unavailable):
    def __init__(self, ids):
        super().__init__()
        self.ids = ids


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
            headers={**trace_headers(), "X-Internal-Token": token},
            # Operator actions compare the whole dataset. Requests never do.
            timeout=(2, 10 if action in REQUEST_ACTIONS else 300),
            allow_redirects=False,
        )
        if result.status_code == 409 and "pending" in result.json():
            raise Pending(result.json()["pending"])
        if result.status_code != 200:
            raise Unavailable
        state = result.json()
        if action not in REQUEST_ACTIONS - {"status"} and state["mode"] not in {
            "auth", "product", "frozen_auth", "frozen_product"
        }:
            raise Unavailable
        return state
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise Unavailable from None


def lock(exclusive=False):
    """Requests share the lock. A change of writer waits for all of them."""
    if connection.vendor == "postgresql":
        shared = "" if exclusive else "_shared"
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT pg_advisory_xact_lock{shared}(127001, 12)")
            cursor.execute("SET LOCAL kronflow.admin_facade = 'enabled'")


def checksum(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def local_access(memberships=None, tenants=None):
    """The same decisions, computed from Django's own tables. None means every row."""
    from apps.rbac.models import MembershipRole, RolePermission

    from .entitlements import entitlements_for_tenant
    from .models import Tenant, TenantMembership

    members = TenantMembership.objects.all()
    links = MembershipRole.objects.all()
    if memberships is not None:
        members = members.filter(pk__in=memberships)
        links = links.filter(membership_id__in=memberships)
    members = list(members.values_list("pk", "tenant_id", "user_id", "status", "user__is_active"))
    needed = {row[1] for row in members}
    plans, grants, assigned = {}, defaultdict(set), defaultdict(list)
    for tenant in Tenant.objects.all() if tenants is None else Tenant.objects.filter(pk__in=needed | set(tenants)):
        end = tenant.subscription_current_period_end
        plans[tenant.pk] = {
            "plan": tenant.plan,
            "status": tenant.subscription_status,
            "entitlements": entitlements_for_tenant(tenant),
            "current_period_end": end.isoformat() if end else None,
            "requires_paid_plan": False,
        }
    allowed = RolePermission.objects.filter(role__tenant_id__in=needed) if tenants is not None else RolePermission.objects
    for role, code in allowed.values_list("role_id", "permission__code"):
        grants[role].add(code)
    for member, role, code, tenant in links.values_list("membership_id", "role_id", "role__code", "role__tenant_id"):
        assigned[member].append((role, code, tenant))
    result = {}
    for key, tenant, user, status, enabled in members:
        roles = [row for row in assigned[key] if row[2] == tenant] if status == "active" and enabled else []
        held = set().union(*(grants[role] for role, _, _ in roles))
        result[str(key)] = {
            "tenant_id": tenant,
            "user_id": user,
            "roles": sorted(code for _, code, _ in roles),
            "permissions": sorted(held.intersection(plans[tenant]["entitlements"])),
        }
    return {"members": result, "plans": {str(key): plan for key, plan in plans.items()}}


def matches(state, doc):
    """Full comparison, for operator actions with the exclusive lock."""
    return state["digest"] == checksum(doc) and state["access"] == checksum(local_access())


def resolve(ids):
    """Finish changes whose outcome never reached Operational. Auth's ledger decides."""
    for change_id in sorted(ids):
        # Held by the request that proposed it until its transaction ends.
        admin_fence.lock_change(change_id)
        remote("settle", change_id=change_id, commit=admin_fence.committed(change_id))


def insist(action, **body):
    for attempt in range(ATTEMPTS):
        try:
            return remote(action, **body)
        except Pending as pending:
            if attempt == ATTEMPTS - 1:
                raise
            resolve(pending.ids)


class ProductAccess:
    """Operational's decisions for one request, fetched when first needed."""

    def __init__(self):
        self.members, self.plans, self.seen = {}, {}, set()

    def fetch(self, **scope):
        found = insist("lookup", **scope)
        self.members.update(found["members"])
        self.plans.update(found["plans"])

    def decision(self, membership):
        key = str(membership.pk)
        if key not in self.members:
            ids = [membership.pk]
            if membership.user_id in self.seen:
                # Listing a person's workspaces. Otherwise ask for one, so that a change
                # open in another of their tenants does not hold this request.
                ids += type(membership).objects.filter(user_id=membership.user_id).values_list("pk", flat=True)
            self.seen.add(membership.user_id)
            self.fetch(memberships=sorted(set(ids)))
        decision = self.members.get(key)
        if decision is None and admin_fence.created("memberships", membership.pk):
            # Newly created during onboarding. The response is released only after product validation.
            return None
        if (
            decision is None
            or decision["tenant_id"] != membership.tenant_id
            or decision["user_id"] != membership.user_id
        ):
            return {"roles": [], "permissions": []}
        return decision

    def plan(self, tenant):
        if str(tenant.pk) not in self.plans:
            self.fetch(tenants=[tenant.pk])
        return self.plans.get(str(tenant.pk))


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
                state = remote("status")
                frozen = state["mode"].startswith("frozen_")
                if frozen and request.method not in {"GET", "HEAD", "OPTIONS"}:
                    raise Unavailable
                if state["mode"] == "auth":
                    return self.get_response(request)
                start_capture()
                if state["mode"] == "frozen_auth":
                    result = self.get_response(request)
                else:
                    resolve(state["stale"])
                    token = access_context.set(ProductAccess())
                    try:
                        result = self.get_response(request)
                    finally:
                        access_context.reset(token)
                if transaction.get_rollback():
                    return result
                changed = admin_fence.drain()
                if changed and result.status_code >= 400:
                    transaction.set_rollback(True)
                elif changed and frozen:
                    raise Unavailable
                elif changed:
                    publish(changed)
                return result
        except (Unavailable, DatabaseError) as error:
            if isinstance(error, DatabaseError):
                logger.warning("admin_facade outcome=database_error kind=%s", type(error).__name__)
            return JsonResponse(
                {
                    "code": "ADMIN_UNAVAILABLE",
                    "message": "Administración no disponible.",
                },
                status=503,
            )


def start_capture():
    if connection.vendor != "postgresql" or not admin_fence.armed():
        raise Unavailable
    admin_fence.capture()


def publish(changed):
    """Propose this transaction's rows. Django commits only if Operational accepts them."""
    change_id = uuid.uuid4().hex
    admin_fence.record(change_id)
    try:
        accepted = insist("change", change_id=change_id, items=changed)
        access = accepted["access"]
        # Both sides must grant exactly the same after the change.
        if access != local_access([int(key) for key in access["members"]], [int(key) for key in access["plans"]]):
            raise Unavailable
        for user_id in accepted["lost"]:
            if not revoke_user_tokens(user_id):
                raise Unavailable
    except Exception:
        transaction.set_rollback(True)
        confirm(change_id, False)
        raise
    transaction.on_commit(lambda: confirm(change_id, True))


def confirm(change_id, commit):
    """Settle at once: external actors may never send Auth another request."""
    try:
        remote("settle", change_id=change_id, commit=commit)
        if commit:
            admin_fence.forget(change_id)
    except (Unavailable, DatabaseError):
        # The ledger still holds the outcome. resolve() applies it later.
        logger.warning("admin_settle outcome=deferred")
