"""The data of a demo company: complete, and only once."""

from __future__ import annotations

import unittest

from sqlalchemy.orm import Session

from app.core.tenant_resolver import TenantContext
from app.schemas.tenant import TenantProvisionRequest
from app.services.demo_seed_service import seed_demo_tenant_data
from app.services.tenant_provisioning_service import provision_tenant
from test_message_identity import PostgresCase


class DemoSeedTests(PostgresCase):
    def test_demo_seed_populates_all_modules_and_is_idempotent(self) -> None:
        with Session(self.engine) as db:
            runtime, _, _ = provision_tenant(
                db,
                TenantProvisionRequest(auth_tenant_id=401, tenant_slug="demo-seed-co", plan="starter"),
            )
            tenant = TenantContext(
                auth_tenant_id=runtime.auth_tenant_id, tenant_slug=runtime.tenant_slug, schema_name=runtime.schema_name,
                tenant_code=runtime.tenant_code, plan=runtime.plan, status=runtime.status,
            )

        def seed():
            with Session(self.engine) as db:
                return seed_demo_tenant_data(db, tenant)

        body = seed()
        self.assertTrue(body["seeded"])
        self.assertFalse(body["already_populated"])
        self.assertEqual(body["counts"]["contacts"], 6)
        self.assertEqual(body["counts"]["leads"], 6)
        self.assertEqual(body["counts"]["conversations"], 4)
        self.assertEqual(body["counts"]["opportunities"], 5)
        self.assertEqual(body["counts"]["ai_proposals"], 2)
        self.assertEqual(body["counts"]["agents"], 2)
        self.assertEqual(body["counts"]["workflows"], 2)
        self.assertEqual(body["counts"]["campaigns"], 1)
        self.assertEqual(body["counts"]["webchat_widgets"], 1)
        self.assertEqual(body["counts"]["privacy_requests"], 1)

        # Calling a second time must be a safe no-op.
        body2 = seed()
        self.assertFalse(body2["seeded"])
        self.assertTrue(body2["already_populated"])


if __name__ == "__main__":
    unittest.main()
