"""Mail writes the same JSON lines as the other services, without recipients or credentials (A-02)."""

import io
import json
import logging

import pytest

from app.json_logs import JsonFormatter
from app.main import redact


@pytest.mark.asyncio
async def test_request_line_carries_the_callers_ids(client):
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter("mail", redact))
    logger = logging.getLogger("kronflow.mail")
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        response = await client.post("/api/v1/emails/send", json={}, headers={"X-Correlation-ID": "op-1", "X-Request-ID": "56912345678"})
        logger.info("to=%s key=%s phone=%s", "ana@example.test", "re_" + "x" * 12, "56912345678")
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    lines = [json.loads(line) for line in buffer.getvalue().splitlines()]
    completed = next(line for line in lines if line["message"] == "request_completed")
    assert (completed["service"], completed["route"], completed["correlation_id"]) == ("mail", "/api/v1/emails/send", "op-1")
    assert completed["status"] == response.status_code
    assert completed["request_id"] == response.headers["X-Request-ID"] != "56912345678"
    text = buffer.getvalue()
    assert "ana@example.test" not in text and "56912345678" not in text and "re_xxx" not in text
