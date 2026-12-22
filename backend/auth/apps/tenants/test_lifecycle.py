from datetime import timedelta
from unittest.mock import patch
import requests
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone
from apps.audit.management.commands.run_iam_retention import execute_iam_retention
from .models import Tenant
from .services import (
    provision_operational_runtime,
    stop_workspace,
    rotate_operational_ingest_key,
)


@override_settings(
    TENANT_LIFECYCLE_ENABLED=True,
    ADMIN_PILOT_URL="",
    OPERATIONAL_SERVICE_URL="http://product.invalid",
    TENANT_LIFECYCLE_PURGE_TOKEN="synthetic",
)
class LifecycleFacadeTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Synthetic")

    @patch("apps.tenants.lifecycle.requests.post")
    def test_commands(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "success": True,
            "data": {
                "runtime": {
                    "status": "active",
                    "schema_name": "tenant_synthetic",
                    "plan": "free",
                }
            },
        }
        runtime, _ = provision_operational_runtime(self.tenant)
        self.assertEqual(runtime.schema_name, "tenant_synthetic")
        self.assertEqual(
            post.call_args.kwargs["json"],
            {"operation": "provision", "slug": "synthetic", "plan": "free"},
        )
        post.return_value.json.return_value = {"status": "suspended"}
        with patch("apps.tenants.services.disconnect_whatsapp") as direct:
            stop_workspace(self.tenant)
            direct.assert_not_called()
        runtime.refresh_from_db()
        self.assertEqual(runtime.status, "suspended")

    @patch("apps.tenants.lifecycle.requests.post")
    def test_no_fallback(self, post):
        post.return_value.status_code = 503
        req = RequestFactory().post("/", HTTP_IDEMPOTENCY_KEY="repeat")
        with patch("apps.tenants.lifecycle.current_request", return_value=req):
            with self.assertRaises(requests.RequestException):
                rotate_operational_ingest_key(self.tenant)
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["headers"]["Idempotency-Key"], "repeat")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    @patch("apps.tenants.lifecycle.requests.post")
    def test_purge_receipt(self, post):
        tenant = self.tenant
        tenant.status = Tenant.Status.PENDING_PURGE
        tenant.pending_purge_at = timezone.now() - timedelta(days=31)
        tenant.purge_after = timezone.now() - timedelta(hours=1)
        tenant.save()
        post.return_value.status_code = 200
        post.return_value.json.side_effect = [
            {"status": "suspended"},
            {"purged": True, "auth_tenant_id": tenant.pk + 1},
            {"status": "suspended"},
            {"purged": True, "auth_tenant_id": tenant.pk},
        ]
        self.assertEqual(execute_iam_retention()["purge_errors"], 1)
        tenant.refresh_from_db()
        self.assertEqual(execute_iam_retention()["purged_tenants"], 1)
        self.assertEqual(
            post.call_args_list[1].kwargs["headers"],
            post.call_args_list[3].kwargs["headers"],
        )
        self.assertFalse(Tenant.objects.filter(pk=tenant.pk).exists())
