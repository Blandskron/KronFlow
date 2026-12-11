"""Webchat replies come from the agent's internal route (AGT-P1-01 in backend/agent/audit/ROADMAP.md)."""

from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

from app.core.config import Settings
from app.services import webchat_service
from app.services.webchat_service import WEBCHAT_FALLBACK_REPLY, _default_reply


WIDGET = SimpleNamespace(agent_id=4)
TENANT = SimpleNamespace(auth_tenant_id=7)
SESSION = SimpleNamespace(conversation_id=41, client_id=12, visitor_name=None)


def _settings(**overrides):
    values = {"_env_file": None, "agent_core_url": "http://agent:8002/", "internal_token": "synthetic-internal"}
    values.update(overrides)
    return Settings(**values)


class _Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class WebchatAgentReplyTests(unittest.TestCase):
    def test_calls_the_internal_route_with_the_internal_token(self):
        sent = []

        def urlopen(request, timeout):
            sent.append((request, timeout))
            body = {"success": True, "data": {"reply": {"type": "text", "content": " Abrimos a las 9. "}}}
            return _Response(json.dumps(body).encode())

        with patch.object(webchat_service, "get_settings", lambda: _settings()), patch.object(webchat_service.urllib.request, "urlopen", urlopen):
            reply = _default_reply(WIDGET, TENANT, SESSION, "¿A qué hora abren?")

        self.assertEqual(reply, "Abrimos a las 9.")
        request, timeout = sent[0]
        self.assertEqual(request.full_url, "http://agent:8002/api/v1/agent/internal/tenants/7/messages")
        self.assertEqual(request.get_header("X-internal-token"), "synthetic-internal")
        self.assertIsNone(request.get_header("Authorization"))
        payload = json.loads(request.data)
        self.assertEqual((payload["tenant_id"], payload["channel"], payload["conversation_id"], payload["agent_id"]), ("7", "webchat", "41", 4))
        self.assertEqual(payload["metadata"]["raw_payload"], {"operational_conversation_id": 41})
        self.assertLessEqual(timeout, 10)

    def test_agent_failures_fall_back_and_are_logged_without_content(self):
        failures = [
            urllib.error.HTTPError("http://agent", 401, "Unauthorized", {}, None),
            urllib.error.URLError("refused"),
            TimeoutError(),
        ]
        for failure in failures:
            def urlopen(request, timeout, failure=failure):
                raise failure

            with self.subTest(failure=type(failure).__name__), \
                    patch.object(webchat_service, "get_settings", lambda: _settings()), \
                    patch.object(webchat_service.urllib.request, "urlopen", urlopen), \
                    self.assertLogs(webchat_service.logger, "WARNING") as logs:
                self.assertEqual(_default_reply(WIDGET, TENANT, SESSION, "dato privado"), WEBCHAT_FALLBACK_REPLY)
            self.assertNotIn("dato privado", "\n".join(logs.output))

    def test_without_agent_url_no_request_is_made(self):
        def urlopen(*_args, **_kwargs):
            raise AssertionError("no request expected")

        with patch.object(webchat_service, "get_settings", lambda: _settings(agent_core_url="")), patch.object(webchat_service.urllib.request, "urlopen", urlopen):
            self.assertEqual(_default_reply(WIDGET, TENANT, SESSION, "Hola"), WEBCHAT_FALLBACK_REPLY)


if __name__ == "__main__":
    unittest.main()
