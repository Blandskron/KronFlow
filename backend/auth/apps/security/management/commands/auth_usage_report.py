"""F1-02: what this installation really uses of Auth. Totals only, never personal data.

Credentials are listed by internal id, because the operator must decide on each one.
"""

import base64
import binascii
import json
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import is_password_usable
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.core.validators import validate_email
from django.db import connection, transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from apps.accounts.models import UserProfile
from apps.audit.models import AuditLog
from apps.contact.models import ContactMessage
from apps.rbac.models import MembershipRole, RolePermission, TenantRole
from apps.security.models import APIKey, MfaDevice, ServiceAccount
from apps.shared.legacy import LEGACY_JWT_AUDIENCE, LEGACY_JWT_ISSUER
from apps.tenants.models import Tenant, TenantInvitation, TenantMembership

ERASED_DOMAIN = "@erased.invalid"
SEEDED_ACCOUNTS = {"auth", "auth-service", "rag-service"}
RECENT_DAYS = 90


def _is_legacy(token):
    """Read issuer and audience only. The signature is irrelevant: these rows are ours."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        audience = claims.get("aud")
    except (AttributeError, IndexError, ValueError, binascii.Error):
        return None
    return claims.get("iss") == LEGACY_JWT_ISSUER or LEGACY_JWT_AUDIENCE in (
        audience if isinstance(audience, list) else [audience]
    )


def _by(queryset, field):
    return dict(queryset.order_by(field).values_list(field).annotate(total=Count("pk")))


def _people(now):
    profiles = {
        user_id: (google, verified)
        for user_id, google, verified in UserProfile.objects.values_list(
            "user_id", "google_subject", "email_verified_at"
        )
    }
    mfa = set(MfaDevice.objects.filter(confirmed_at__isnull=False).values_list("user_id", flat=True))
    tenants = Counter(
        TenantMembership.objects.filter(status=TenantMembership.Status.ACTIVE).values_list("user_id", flat=True)
    )
    fields = "id email password is_active is_staff is_superuser last_login".split()
    users = list(get_user_model().objects.values(*fields))
    current = [u for u in users if not u["email"].endswith(ERASED_DOMAIN)]
    emails = Counter(u["email"].strip().casefold() for u in current)
    recent = now - timedelta(days=RECENT_DAYS)
    totals = Counter({"total": len(users), "erased": len(users) - len(current)})
    active, review = Counter(), Counter()
    for user in current:
        google, verified = profiles.get(user["id"], (None, None))
        email = user["email"].strip()
        try:
            validate_email(email)
            invalid = False
        except ValidationError:
            invalid = bool(email)
        problems = {
            "email_missing": not email,
            "email_invalid": invalid,
            "email_duplicated": bool(email) and emails[email.casefold()] > 1,
        }
        review.update(name for name, found in problems.items() if found)
        review["people"] += any(problems.values())
        totals["active" if user["is_active"] else "inactive"] += 1
        if not user["is_active"]:
            continue
        password = is_password_usable(user["password"])
        active.update(
            name
            for name, found in {
                "email_unverified": verified is None,
                "google": bool(google),
                "google_without_password": bool(google) and not password,
                "without_password_or_google": not google and not password,
                "mfa": user["id"] in mfa,
                "one_tenant": tenants[user["id"]] == 1,
                "several_tenants": tenants[user["id"]] > 1,
                "without_tenant": not tenants[user["id"]],
                "platform_admins": user["is_superuser"],
                "django_admin_access": user["is_staff"],
                "signed_in_recently": bool(user["last_login"] and user["last_login"] >= recent),
                "never_signed_in": user["last_login"] is None,
            }.items()
            if found
        )
    names = (
        "email_unverified google google_without_password without_password_or_google mfa one_tenant several_tenants "
        "without_tenant platform_admins django_admin_access signed_in_recently never_signed_in"
    ).split()
    return {
        **{name: totals[name] for name in ("total", "active", "inactive", "erased")},
        "of_active": {name: active[name] for name in names},
        "needs_manual_review": {
            name: review[name] for name in ("people", "email_missing", "email_invalid", "email_duplicated")
        },
    }


def _credentials(now):
    def usable(row):
        return row["status"] == "active" and (row["expires_at"] is None or row["expires_at"] > now)

    def day(value):
        return value.date().isoformat() if value else None

    accounts = ServiceAccount.objects.order_by("id").values("id", "name", "status", "expires_at", "last_used_at")
    keys = APIKey.objects.order_by("id").values("id", "status", "expires_at", "created_at")
    return {
        "service_accounts": [
            {
                "id": row["id"],
                "seeded": row["name"] in SEEDED_ACCOUNTS,
                "usable": usable(row),
                "last_used": day(row["last_used_at"]),
            }
            for row in accounts
        ],
        # Nothing authenticates with these keys or records their use, so "unused" cannot be proven here.
        "api_keys": [
            {"id": row["id"], "usable": usable(row), "created": day(row["created_at"]), "last_used": "not_tracked"}
            for row in keys
        ],
    }


def _refresh_tokens(now):
    live = OutstandingToken.objects.filter(expires_at__gt=now, blacklistedtoken__isnull=True)
    kinds = Counter(_is_legacy(token) for token in live.values_list("token", flat=True).iterator())
    return {"current": kinds[False], "flowkron": kinds[True], "unreadable": kinds[None]}


def build_report(now=None):
    now = now or timezone.now()
    with transaction.atomic():
        # The outermost transaction only: PostgreSQL then guarantees one snapshot and no writes.
        if connection.vendor == "postgresql" and not connection.savepoint_ids:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return {
            "format": "kronflow-auth-usage/v1",
            "date": now.date().isoformat(),
            "recent_days": RECENT_DAYS,
            "settings": {
                "self_signup": settings.AUTH_SELF_SIGNUP_ENABLED,
                "google": bool(settings.GOOGLE_OAUTH_CLIENT_ID),
            },
            "people": _people(now),
            "tenants": {
                "by_status": _by(Tenant.objects.all(), "status"),
                "by_plan": _by(Tenant.objects.all(), "plan"),
            },
            "credentials": _credentials(now),
            "live_refresh_tokens": _refresh_tokens(now),
            "rows_to_move": {
                "memberships": TenantMembership.objects.count(),
                "largest_tenant_members": max(_by(TenantMembership.objects.all(), "tenant_id").values(), default=0),
                "pending_invitations": TenantInvitation.objects.filter(
                    status=TenantInvitation.Status.PENDING, expires_at__gt=now
                ).count(),
                "roles": TenantRole.objects.count(),
                "role_permissions": RolePermission.objects.count(),
                "membership_roles": MembershipRole.objects.count(),
                "contact_messages": ContactMessage.objects.count(),
                "audit_events": AuditLog.objects.count(),
            },
        }


class Command(BaseCommand):
    help = "Muestra en JSON, solo con totales y sin escribir nada, qué usa esta instalación de Auth."

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(build_report(), indent=2, sort_keys=True))
