"""Facade rules that need no PostgreSQL. deploy/bootstrap/admin_cutover_smoke.py covers the rest."""

from datetime import datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.rbac.models import MembershipRole
from apps.rbac.services import permissions_for_membership, roles_for_membership
from apps.tenants import admin_facade as facade
from apps.tenants import admin_fence
from apps.tenants.admin_export import FIELDS, snapshot
from apps.tenants.entitlements import subscription_summary
from apps.tenants.models import Tenant, TenantMembership
from apps.tenants.services import create_owned_tenant


def answer(status, body=None):
    return Mock(status_code=status, json=Mock(return_value=body or {}))


@override_settings(ADMIN_PILOT_URL="http://localhost:18091", ADMIN_PILOT_INTERNAL_TOKEN="context-example")
class FacadeTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner, self.other = (users.create_user(username=n, email=f"{n}@example.test") for n in ("owner", "other"))
        self.tenant, self.first = create_owned_tenant(self.owner, "First")
        self.second, _ = create_owned_tenant(self.other, "Second")
        self.guest = TenantMembership.objects.create(tenant=self.tenant, user=self.other, status="active")
        MembershipRole.objects.create(membership=self.guest, role=self.tenant.roles.get(code="MANAGER"))

    def test_bulk_decisions_equal_the_ones_auth_grants(self):
        suspended = TenantMembership.objects.create(tenant=self.second, user=self.owner, status="suspended")
        MembershipRole.objects.create(membership=suspended, role=self.second.roles.get(code="VIEWER"))
        Tenant.objects.filter(pk=self.second.pk).update(status="suspended")
        everything = facade.local_access()
        for member in TenantMembership.objects.select_related("tenant", "user"):
            active = member.status == "active"
            self.assertEqual(everything["members"][str(member.pk)], {
                "tenant_id": member.tenant_id,
                "user_id": member.user_id,
                "roles": sorted(roles_for_membership(member)) if active else [],
                "permissions": permissions_for_membership(member) if active else [],
            })
        for tenant in Tenant.objects.all():
            self.assertEqual(everything["plans"][str(tenant.pk)], subscription_summary(tenant))
        some = facade.local_access([self.guest.pk], [self.second.pk])
        self.assertEqual(set(some["members"]), {str(self.guest.pk)})
        self.assertEqual(some["members"][str(self.guest.pk)], everything["members"][str(self.guest.pk)])
        self.assertEqual(some["plans"], everything["plans"])

    def test_product_decides_and_an_unknown_membership_gets_nothing(self):
        stored = facade.local_access()
        stored["members"][str(self.first.pk)].update(roles=["VIEWER"], permissions=["users.read"])
        del stored["members"][str(self.guest.pk)]
        lookup = Mock(side_effect=lambda action, **scope: stored)
        token = facade.access_context.set(facade.ProductAccess())
        try:
            with patch.object(facade, "remote", lookup), patch.object(admin_fence, "created", return_value=False):
                self.assertEqual(permissions_for_membership(self.first), ["users.read"])
                self.assertEqual(roles_for_membership(self.first), ["VIEWER"])
                self.assertEqual(permissions_for_membership(self.guest), [])
            with patch.object(facade, "remote", lookup), patch.object(admin_fence, "created", return_value=True):
                self.assertIn("crm.manage", permissions_for_membership(self.guest))
        finally:
            facade.access_context.reset(token)
        self.assertEqual({call.args[0] for call in lookup.call_args_list}, {"lookup"})

    def test_pending_changes_are_settled_from_the_ledger_and_retried(self):
        sent = []
        replies = iter([answer(409, {"pending": ["b", "a"]}), answer(200, {}), answer(200, {}), answer(200, {"ok": 1})])

        def post(url, json, **options):
            sent.append((url.rsplit("/", 1)[1], json))
            return next(replies)

        with patch.object(facade.requests, "post", post), patch.object(admin_fence, "lock_change"), \
                patch.object(admin_fence, "committed", side_effect=lambda key: key == "a"):
            self.assertEqual(facade.insist("lookup", tenants=[1]), {"ok": 1})
        self.assertEqual(sent[1:3], [
            ("settle", {"change_id": "a", "commit": True}), ("settle", {"change_id": "b", "commit": False}),
        ])

    def test_outage_and_freeze_block_with_503(self):
        client = APIClient()
        client.force_authenticate(self.owner)
        path = f"/api/v1/tenants/{self.tenant.pk}/"
        for reply in (answer(503), answer(409), answer(200, {"mode": "unknown"}),
                      answer(200, {"mode": "frozen_auth", "pending": [], "stale": []}),
                      # Without PostgreSQL barriers the product can never be the writer.
                      answer(200, {"mode": "product", "pending": [], "stale": []})):
            with self.subTest(reply=reply.json()), patch.object(facade.requests, "post", return_value=reply):
                self.assertEqual(client.patch(path, {"name": "No"}, format="json").status_code, 503)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.name, "First")

    def test_captured_rows_use_the_export_format(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(purge_after=datetime(2027, 1, 2, 3, 4, 5, 120, timezone.utc))
        exported = snapshot()
        self.assertEqual(admin_fence.contract("actors", {"id": self.owner.pk, "is_active": True}), exported["actors"][0])
        for section in FIELDS:
            for row in exported[section]:
                # PostgreSQL writes the same instant in the session's time zone.
                raw = {k: v.replace("+00:00", "Z") if isinstance(v, str) and v.endswith("+00:00") else v
                       for k, v in row.items()}
                self.assertEqual(admin_fence.contract(section, {**raw, "extra": "ignored"}), row)
