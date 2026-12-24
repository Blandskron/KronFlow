from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, TestCase, TransactionTestCase
from rest_framework.test import APIRequestFactory

from apps.rbac.models import Permission
from apps.shared.permissions import HasTenantPermission, RequiresMfaForCriticalAction
from apps.security.models import APIKey, ServiceAccount, SigningKey
from apps.security.services import jwks_payload, rotate_signing_key
from apps.tenants.models import Tenant


class SigningKeyTests(TestCase):
    def test_rotation_keeps_previous_key_inactive_for_jwks_compatibility(self):
        first = rotate_signing_key()
        second = rotate_signing_key()

        first.refresh_from_db()
        kids = {item["kid"] for item in jwks_payload()["keys"]}

        self.assertEqual(first.status, SigningKey.Status.INACTIVE)
        self.assertEqual(second.status, SigningKey.Status.ACTIVE)
        self.assertIn(first.kid, kids)
        self.assertIn(second.kid, kids)


class RetiredMachineCredentialTests(TransactionTestCase):
    """Nothing issues them, and an installation that had them keeps only their history."""

    def migrate(self, *targets):
        executor = MigrationExecutor(connection)
        executor.migrate(list(targets))
        return executor.loader.project_state(list(targets)).apps

    def test_migration_deactivates_them_and_removes_their_permissions(self):
        latest = [node for node in MigrationExecutor(connection).loader.graph.leaf_nodes() if node[0] in ("security", "rbac")]
        self.addCleanup(self.migrate, *latest)
        old = self.migrate(("security", "0003_password_reset_attempts"), ("rbac", "0002_seed_vendedor_role"))
        tenant = Tenant.objects.create(name="Acme", legal_name="Acme")
        role = old.get_model("rbac", "TenantRole").objects.create(tenant_id=tenant.pk, code="CUSTOM", name="Custom")
        permissions = old.get_model("rbac", "Permission").objects
        for code in ("api_keys.manage", "service_accounts.manage", "members.manage"):
            permission, _ = permissions.get_or_create(code=code, defaults={"resource": "x", "action": "y"})
            old.get_model("rbac", "RolePermission").objects.create(role=role, permission=permission)
        for status in ("active", "revoked"):
            ServiceAccount.objects.create(name=status, client_id=status, secret_hash="h", status=status)
            APIKey.objects.create(tenant=tenant, name=status, prefix="p", key_hash=status, status=status)
        self.migrate(*latest)
        self.assertEqual(dict(ServiceAccount.objects.values_list("name", "status")), {"active": "disabled", "revoked": "revoked"})
        self.assertEqual(set(APIKey.objects.values_list("status", flat=True)), {"revoked"})
        self.assertIsNotNone(APIKey.objects.get(name="active").revoked_at)
        kept = Permission.objects.filter(tenant_roles=role.pk).values_list("code", flat=True)
        self.assertEqual(list(kept), ["members.manage"])

    def test_the_seed_creates_none(self):
        call_command("seed_iam", stdout=StringIO())
        call_command("seed_iam_advanced", stdout=StringIO())
        self.assertFalse(ServiceAccount.objects.exists())
        self.assertFalse(Permission.objects.filter(code__in=["api_keys.manage", "service_accounts.manage"]).exists())
        self.assertTrue(SigningKey.objects.exists())


class SessionRiskTests(TestCase):
    def test_new_session_gets_risk_flag(self):
        from apps.sessions.models import UserSession
        from apps.sessions.services import evaluate_session_risk
        from apps.tenants.models import TenantMembership

        user = get_user_model().objects.create_user(username="u@example.com", email="u@example.com")
        tenant = Tenant.objects.create(name="Acme", legal_name="Acme")
        membership = TenantMembership.objects.create(user=user, tenant=tenant, status="active")
        request = RequestFactory().get("/", HTTP_USER_AGENT="pytest-agent", REMOTE_ADDR="127.0.0.1")
        session = UserSession.objects.create_from_request(user=user, membership=membership, request=request)

        flags = evaluate_session_risk(session, request)

        self.assertIn("NEW_DEVICE", flags)
        self.assertGreater(session.risk_score, 0)


class PermissionHardeningTests(TestCase):
    def test_tenant_permission_requires_matching_token_tenant_and_membership(self):
        from apps.tenants.models import TenantMembership

        user = get_user_model().objects.create_user(username="u@example.com", email="u@example.com")
        tenant = Tenant.objects.create(name="Acme", legal_name="Acme", plan=Tenant.Plan.STARTER, subscription_status=Tenant.SubscriptionStatus.ACTIVE)
        TenantMembership.objects.create(user=user, tenant=tenant, status="active")
        request = APIRequestFactory().get("/", HTTP_X_TENANT_ID=str(tenant.id + 1))
        request.user = user
        request.auth = {"tenant_id": str(tenant.id), "permissions": ["members.manage"]}
        request.query_params = {}
        request.data = {}
        view = type("View", (), {"required_permission": "members.manage"})()

        self.assertFalse(HasTenantPermission().has_permission(request, view))

    def test_tenant_permission_uses_current_workspace_status(self):
        from apps.rbac.models import MembershipRole, TenantRole
        from apps.rbac.services import seed_roles_for_tenant
        from apps.tenants.models import TenantMembership

        user = get_user_model().objects.create_user(username="u@example.com", email="u@example.com")
        tenant = Tenant.objects.create(name="Free Co", legal_name="Free Co")
        membership = TenantMembership.objects.create(user=user, tenant=tenant, status="active")
        seed_roles_for_tenant(tenant)
        MembershipRole.objects.create(membership=membership, role=TenantRole.objects.get(tenant=tenant, code="TENANT_OWNER"))
        request = APIRequestFactory().post("/", {"tenant_id": tenant.id}, format="json")
        request.user = user
        request.auth = {"tenant_id": str(tenant.id), "permissions": ["members.manage"]}
        view = type("View", (), {"required_permission": "members.manage"})()

        self.assertTrue(HasTenantPermission().has_permission(request, view))

        tenant.status = Tenant.Status.SUSPENDED
        tenant.save(update_fields=["status"])
        self.assertFalse(HasTenantPermission().has_permission(request, view))

    def test_critical_action_requires_mfa_claim(self):
        user = get_user_model().objects.create_user(username="u@example.com", email="u@example.com")
        request = APIRequestFactory().post("/")
        request.user = user
        request.auth = {"amr": "pwd"}

        self.assertFalse(RequiresMfaForCriticalAction().has_permission(request, None))
