import json
from typing import Any

from fastapi import HTTPException


def parse_json_object(raw_body: bytes) -> dict[str, Any]:
    """Decode a webhook body that must be a JSON object; malformed input is a 400, not a 500."""
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook body must be a JSON object")
    return payload
