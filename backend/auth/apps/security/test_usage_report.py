"""F1-02: the usage report counts every case, reveals nobody and writes nothing."""

import json
from datetime import timedelta
from io import StringIO

import jwt
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import UserProfile
from apps.contact.models import ContactMessage
from apps.security.management.commands import auth_usage_report as report
from apps.security.models import APIKey, MfaDevice, ServiceAccount
from apps.tenants.models import Tenant, TenantInvitation, TenantMembership


def person(name, email=None, password="synthetic-pass-123", google=None, verified=True, mfa=False, **fields):
    user = get_user_model().objects.create_user(
        username=name, email=f"{name}@example.test" if email is None else email, password=password, **fields
    )
    UserProfile.objects.update_or_create(
        user=user,
        defaults={"google_subject": google, "email_verified_at": timezone.now() if verified else None},
    )
    if mfa:
        MfaDevice.objects.create(user=user, secret="synthetic", confirmed_at=timezone.now())
    return user


def service_account(name, **fields):
    """As the previous version left it."""
    return ServiceAccount.objects.create(name=name, client_id=f"svc_{name}", secret_hash="h", **fields)


def legacy_token(user):
    token = RefreshToken.for_user(user)
    row = OutstandingToken.objects.get(jti=token["jti"])
    token["iss"], token["aud"] = "flowkron-auth-service", "flowkron"
    row.token = jwt.encode(dict(token.payload), "synthetic-key-only-for-this-test-row", algorithm="HS256")
    row.save()
    return row


class UsageReportTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.ana = person("ana", mfa=True, is_staff=True, is_superuser=True, last_login=now)
        self.leo = person("leo", google="google-subject-1", password=None, last_login=now - timedelta(days=200))
        self.eva = person("eva", verified=False)
        person("same1", email="Shared@example.test")
        person("same2", email="shared@example.test", is_active=False)
        person("noemail", email="")
        person("broken", email="not-an-address", password=None)
        gone = person("gone", is_active=False)
        gone.email = f"anon-{gone.id}@erased.invalid"
        gone.save()
        MfaDevice.objects.create(user=self.eva, secret="unconfirmed")

        self.alpha = Tenant.objects.create(name="Alpha Secret Name", legal_name="Alpha")
        beta = Tenant.objects.create(name="Beta", legal_name="Beta", status="suspended", plan="pro")
        for tenant, user, status in (
            (self.alpha, self.ana, "active"), (beta, self.ana, "active"),
            (self.alpha, self.leo, "active"), (self.alpha, self.eva, "revoked"),
        ):
            TenantMembership.objects.create(tenant=tenant, user=user, status=status)
        for number, days in ((1, 1), (2, -1)):
            TenantInvitation.objects.create(
                tenant=self.alpha, email="invitee@example.test", token_hash=str(number),
                expires_at=now + timedelta(days=days),
            )
        ContactMessage.objects.create(name="Visitor", email="visitor@example.test", message="Hi", accept_terms=True)

    def test_people_tenants_and_volume(self):
        data = report.build_report()
        people = data["people"]
        self.assertEqual({k: people[k] for k in ("total", "active", "inactive", "erased")},
                         {"total": 8, "active": 6, "inactive": 1, "erased": 1})
        self.assertEqual(people["of_active"], {
            "email_unverified": 1, "google": 1, "google_without_password": 1, "without_password_or_google": 1,
            "mfa": 1, "one_tenant": 1, "several_tenants": 1, "without_tenant": 4, "platform_admins": 1,
            "django_admin_access": 1, "signed_in_recently": 1, "never_signed_in": 4,
        })
        self.assertEqual(people["needs_manual_review"], {
            "people": 4, "email_missing": 1, "email_invalid": 1, "email_duplicated": 2,
        })
        self.assertEqual(data["tenants"], {
            "by_status": {"active": 1, "suspended": 1}, "by_plan": {"free": 1, "pro": 1},
        })
        rows = data["rows_to_move"]
        self.assertEqual(
            (rows["memberships"], rows["largest_tenant_members"], rows["pending_invitations"], rows["contact_messages"]),
            (4, 3, 1, 1),
        )

    def test_credentials_show_real_use(self):
        service_account("custom integration", last_used_at=timezone.now())
        service_account("auth")
        service_account("rag-service", expires_at=timezone.now() - timedelta(days=1))
        APIKey.objects.create(tenant=self.alpha, name="k", prefix="p", key_hash="h")
        data = report.build_report()["credentials"]
        today = timezone.now().date().isoformat()
        self.assertEqual(
            [(a["seeded"], a["usable"], a["last_used"]) for a in data["service_accounts"]],
            [(False, True, today), (True, True, None), (True, False, None)],
        )
        self.assertEqual([(k["usable"], k["last_used"]) for k in data["api_keys"]], [(True, "not_tracked")])

    def test_only_live_flowkron_tokens_count(self):
        RefreshToken.for_user(self.ana)
        legacy_token(self.ana)
        BlacklistedToken.objects.create(token=legacy_token(self.ana))
        expired = legacy_token(self.ana)
        OutstandingToken.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        OutstandingToken.objects.create(
            user=self.ana, jti="odd", token="not-a-token", created_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(report.build_report()["live_refresh_tokens"], {"current": 1, "flowkron": 1, "unreadable": 1})

    def test_output_is_repeatable_reveals_nobody_and_only_reads(self):
        account = service_account("private partner")
        token = str(RefreshToken.for_user(self.ana))
        outputs = []
        with CaptureQueriesContext(connection) as queries:
            for _ in range(2):
                out = StringIO()
                call_command("auth_usage_report", stdout=out)
                outputs.append(out.getvalue())
        self.assertEqual(outputs[0], outputs[1])
        json.loads(outputs[0])
        for private in ("example.test", "not-an-address", "ana", "google-subject", "Alpha", "Visitor",
                        account.name, account.client_id, token):
            self.assertNotIn(private, outputs[0])
        verbs = {q["sql"].split()[0].upper() for q in queries.captured_queries}
        # DECLARE is how Django reads a large result on PostgreSQL.
        self.assertLessEqual(verbs, {"SELECT", "DECLARE", "SAVEPOINT", "RELEASE"})


class EmptyAndReadOnlyTests(TransactionTestCase):
    def test_empty_installation(self):
        data = report.build_report()
        self.assertEqual(data["people"]["total"], 0)
        self.assertEqual(data["rows_to_move"]["largest_tenant_members"], 0)

    def test_postgresql_refuses_writes(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL only")
        original = report._people
        report._people = lambda now: Tenant.objects.create(name="x", legal_name="x")
        try:
            with self.assertRaisesMessage(DatabaseError, "read-only"):
                report.build_report()
        finally:
            report._people = original
        self.assertFalse(Tenant.objects.exists())
