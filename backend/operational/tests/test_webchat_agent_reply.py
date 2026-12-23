"""Webchat replies come from the agent's internal route (AGT-P1-01 in backend/agent/AUDIT.md)."""

import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.core.outbound import OutboundError, OutboundResponse
from app.services import webchat_service
from app.services.webchat_service import WEBCHAT_FALLBACK_REPLY, _default_reply


WIDGET = SimpleNamespace(agent_id=4)
TENANT = SimpleNamespace(auth_tenant_id=7)
SESSION = SimpleNamespace(conversation_id=41, client_id=12, visitor_name=None)


def _settings(**overrides):
    values = {"_env_file": None, "agent_core_url": "http://agent:8002/", "agent_service_token": "synthetic-internal"}
    values.update(overrides)
    return Settings(**values)


class WebchatAgentReplyTests(unittest.TestCase):
    def _reply(self, request, body="Hola", **settings):
        with patch.object(webchat_service, "get_settings", lambda: _settings(**settings)), \
                patch.object(webchat_service, "request_internal", request):
            return _default_reply(WIDGET, TENANT, SESSION, body)

    def test_calls_the_internal_route_with_the_internal_token(self):
        sent = []

        def request(method, url, *, headers, payload, timeout):
            sent.append((method, url, headers, payload, timeout))
            body = {"success": True, "data": {"reply": {"type": "text", "content": " Abrimos a las 9. "}}}
            return OutboundResponse(200, body=json.dumps(body).encode())

        self.assertEqual(self._reply(request, "¿A qué hora abren?"), "Abrimos a las 9.")
        method, url, headers, payload, timeout = sent[0]
        self.assertEqual((method, url), ("POST", "http://agent:8002/api/v1/agent/internal/tenants/7/messages"))
        self.assertEqual(headers, {"X-Internal-Token": "synthetic-internal"})
        self.assertEqual((payload["tenant_id"], payload["channel"], payload["conversation_id"], payload["agent_id"]), ("7", "webchat", "41", 4))
        self.assertEqual(payload["metadata"]["raw_payload"], {"operational_conversation_id": 41})
        self.assertLessEqual(timeout, 10)

    def test_agent_failures_fall_back_and_are_logged_without_content(self):
        for outcome in (
            OutboundResponse(401),
            OutboundResponse(302),
            OutboundResponse(200, body=b"not json"),
            OutboundError("outbound_network_error"),
            OutboundError("outbound_timeout"),
        ):
            with self.subTest(outcome=outcome), self.assertLogs(webchat_service.logger, "WARNING") as logs:
                self.assertEqual(self._reply(Mock(side_effect=[outcome]), "dato privado"), WEBCHAT_FALLBACK_REPLY)
            self.assertNotIn("dato privado", "\n".join(logs.output))

    def test_without_agent_url_no_request_is_made(self):
        request = Mock()
        self.assertEqual(self._reply(request, agent_core_url=""), WEBCHAT_FALLBACK_REPLY)
        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
