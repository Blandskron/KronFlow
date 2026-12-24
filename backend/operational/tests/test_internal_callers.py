"""Each caller reaches its own internal routes only, and the log says who called."""

import unittest

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.main import app
from test_trace_and_signals import captured_lines

TOKENS = {"auth": "synthetic-auth", "agent": "synthetic-agent", "mail": "synthetic-mail", "operator": "synthetic-operator",
          "bff": "synthetic-bff"}
OTHERS = {"baileys": "synthetic-baileys", "to-agent": "synthetic-to-agent", "to-baileys": "synthetic-to-baileys", "none": ""}


def allowed_for(method, path):
    if path in ("/internal/metrics", "/internal/migrations/run-all"):
        return {"operator"}
    if path == "/internal/email-events":
        return {"mail"}
    if path in ("/internal/identity/v1/context", "/internal/identity/v1/auth"):
        return {"agent"}
    if path.startswith("/internal/identity/"):
        return {"bff"}
    if path == "/internal/tenants/{tenant_id}/runtime" or path == "/internal/tenants/{tenant_id}/context/documents":
        return {"auth", "agent"}
    return {"agent"} if "/context/" in path else {"auth"}


class Reached(Exception):
    """The request passed the credential check."""


class InternalCallerTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(
            _env_file=None, internal_token=TOKENS["auth"], agent_caller_token=TOKENS["agent"], operator_token=TOKENS["operator"], mail_caller_token=TOKENS["mail"],
            bff_caller_token=TOKENS["bff"],
            baileys_internal_token=OTHERS["baileys"], agent_service_token=OTHERS["to-agent"],
            baileys_service_token=OTHERS["to-baileys"],
        )

        def database():
            raise Reached

        app.dependency_overrides[get_settings] = lambda: self.settings
        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def status(self, method, path, token):
        """None when the request got past the credential, to its database or its validation."""
        try:
            response = self.client.request(method, path.replace("{action}", "read").replace("{tenant_id}", "1"),
                                           headers={"X-Internal-Token": token})
        except Reached:
            return None
        return response.status_code if response.status_code in (401, 403) else None

    def test_every_internal_route_by_every_credential(self):
        routes = [
            (method.upper(), path) for path, item in app.openapi()["paths"].items() if path.startswith("/internal/")
            for method in item
        ]
        self.assertGreater(len(routes), 25)
        hidden = [("POST", "/internal/landing/{action}"), ("POST", "/internal/product-privacy/{action}")]
        for method, path in routes + hidden:
            # Numbers for every other parameter of the route.
            url = path
            for name in ("document_id", "rule_id", "trace_id", "conversation_id", "session_id"):
                url = url.replace("{" + name + "}", "1")
            for caller, token in TOKENS.items():
                expected = None if caller in allowed_for(method, path) else 403
                if (method, path) in hidden and expected is None:
                    continue  # These also ask for a second credential.
                self.assertEqual(self.status(method, url, token), expected, (method, path, caller))
            for name, token in OTHERS.items():
                self.assertEqual(self.status(method, url, token), 401, (method, path, name))

    def test_both_credentials_work_during_a_rotation(self):
        self.settings.agent_caller_token = "synthetic-new\nsynthetic-agent"
        path = "/internal/tenants/1/context/status"
        for token, expected in (("synthetic-new", None), ("synthetic-agent", None), ("synthetic-new synthetic-agent", 401)):
            self.assertEqual(self.status("GET", path, token), expected, token)

    def test_the_log_names_the_caller_even_when_refused(self):
        with captured_lines() as lines:
            self.status("GET", "/internal/metrics", TOKENS["agent"])
            self.status("GET", "/internal/metrics", "unknown")
        seen = [(line["status"], line.get("caller")) for line in lines if line["message"] == "request_completed"]
        self.assertEqual(seen, [(403, "agent"), (401, None)])


if __name__ == "__main__":
    unittest.main()
