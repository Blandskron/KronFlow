"""Session context for the BFF, and the shared contract with its service (`backend/bff`).

The service carries its own tests. The previous module stays here as its rollback until it is retired.
"""

import ast
import re
import time
import unittest
from pathlib import Path

from app.core import external_identity
from app.services import identity_authority as identity
from app.services.identity_authority import external_session
from test_external_identity import ISSUER, SUBJECT, IdentityCase

BACKEND = Path(__file__).resolve().parents[2]


class SharedContractTests(unittest.TestCase):
    """Both copies validate tokens and sessions the same way: only the names of the imports differ."""

    RENAMED = {
        "_opener": "opener", "api_opener": "opener", "_TRANSPORT_ERRORS": "TRANSPORT_ERRORS",
        "_NoRedirect": "NoRedirect", "(OSError, ValueError, http.client.HTTPException)": "TRANSPORT_ERRORS",
    }

    def definitions(self, path):
        source = (BACKEND / path).read_text(encoding="utf-8")
        for old, new in self.RENAMED.items():
            source = re.sub(rf"(?<!\w){re.escape(old)}(?!\w)", new, source)
        return {
            getattr(node, "name", None) or ast.unparse(node.targets[0]): ast.dump(node)
            for node in ast.parse(source).body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Assign))
        }

    def test_the_service_and_the_previous_module_do_not_diverge(self):
        for old, new, own in (
            ("operational/app/services/bff_oidc.py", "bff/app/oidc.py", set()),
            ("operational/app/services/bff_store.py", "bff/app/store.py", set()),
            # Only how each one reads its configuration and writes its logs.
            ("operational/app/identity_bff.py", "bff/app/main.py", {"Settings", "create_app"}),
        ):
            old, new = self.definitions(old), self.definitions(new)
            self.assertGreater(len(old), 5)
            self.assertEqual({k: v for k, v in old.items() if k not in own}, {k: new.get(k) for k in old if k not in own})

    def test_the_transport_is_the_one_of_the_apis(self):
        profile, own = self.definitions("operational/app/core/external_identity.py"), self.definitions("bff/app/transport.py")
        for name in ("NoRedirect", "opener", "is_opaque", "is_trusted_address", "_PRIVATE_HOST", "MAX_RESPONSE_BYTES"):
            self.assertEqual(profile[name], own[name], name)
        self.assertTrue(external_identity.is_opaque("opaque"))


class DeploymentTests(unittest.TestCase):
    def test_the_bff_is_disabled_by_default(self):
        root = BACKEND.parent
        service = (root / "deploy/compose/bff.yml").read_text(encoding="utf8")
        self.assertIn('profiles: ["bff"]', service)
        self.assertNotRegex(service, r"postgres|DATABASE")
        self.assertRegex((root / ".env.example").read_text(encoding="utf8"), r"(?m)^COMPOSE_PROFILES=$")
        self.assertIn("bffUrl: ''", (root / "frontend/app/src/environments/environment.ts").read_text(encoding="utf8"))


class ContextTests(IdentityCase):
    def test_session_context_lists_only_active_tenants(self):
        actor = self.data["actors"][0]["id"]
        now = time.time()
        with self.assertRaises(identity.Denied):
            external_session(self.db, ISSUER, SUBJECT, now)
        identity.transition(self.db, actor, "linking", 0, ISSUER, SUBJECT, now=now - 20)
        identity.transition(self.db, actor, "external", 1, now=now - 10)
        found = external_session(self.db, ISSUER, SUBJECT, now)
        self.assertEqual([t["tenant_id"] for t in found["tenants"]], [self.data["memberships"][0]["tenant_id"]])
        self.assertEqual(found["tenants"][0]["roles"], ["TENANT_OWNER"])
        one = identity.external_context(self.db, ISSUER, SUBJECT, found["tenants"][0]["tenant_id"], now)
        self.assertEqual(one["permissions"], found["tenants"][0]["permissions"])
        with self.assertRaises(identity.Denied):
            external_session(self.db, ISSUER, SUBJECT, now - 10)


if __name__ == "__main__":
    unittest.main()
