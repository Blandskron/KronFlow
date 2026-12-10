"""Log hygiene for credentials that clients may place in URLs.

The voice media-stream WebSocket accepts its scoped credential as ``?api_key=`` because
some telephony providers cannot set headers; uvicorn logs the full request line, so the
value is redacted before any handler formats it.
"""

import logging
import re

_SECRET_QUERY_RE = re.compile(r"(?i)\b(api_key|token|ingest_key|signature)=[^&\s\"']+")


def redact_secrets(text: str) -> str:
    return _SECRET_QUERY_RE.sub(lambda match: f"{match.group(1)}=[REDACTED]", text)


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(redact_secrets(arg) if isinstance(arg, str) else arg for arg in record.args)
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        return True


def install_redaction(logger_names=("uvicorn", "uvicorn.error", "uvicorn.access", "app")) -> None:
    for name in logger_names:
        logger = logging.getLogger(name)
        if not any(isinstance(existing, RedactSecretsFilter) for existing in logger.filters):
            logger.addFilter(RedactSecretsFilter())
