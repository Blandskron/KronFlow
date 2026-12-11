import logging
import re

from app.infrastructure.llm.pii_scrubber import is_valid_chilean_rut

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
RUT_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,2}\.?\d{3}\.?\d{3}-[\dkK])(?![A-Za-z0-9])")
BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE)
# WhatsApp conversation ids are the customer's phone digits; they reach logs through URLs.
# Not adjacent to word characters, dots or dashes, so UUID groups and decimals are left alone.
PHONE_RE = re.compile(r"(?<![\w.-])\+?\d{9,15}(?![\w.-])")
# Every request URL these clients log can carry a conversation id (a phone number on WhatsApp).
QUIET_LOGGERS = ("httpx", "httpcore")
SERVER_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def sanitize_log_text(text: str) -> str:
    masked = BEARER_RE.sub("Bearer [REDACTED_TOKEN]", text)
    masked = EMAIL_RE.sub("[REDACTED_EMAIL]", masked)
    masked = RUT_RE.sub(lambda m: "[REDACTED_RUT]" if is_valid_chilean_rut(m.group(1)) else m.group(1), masked)
    masked = PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


class PiiRedactingLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = sanitize_log_text(rendered)
            record.args = ()
        except Exception:
            pass
        return True


def _install(target) -> None:
    if not any(isinstance(f, PiiRedactingLogFilter) for f in target.filters):
        target.addFilter(PiiRedactingLogFilter())


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    root = logging.getLogger()
    # Logger filters only see records created on that logger; records from module loggers
    # propagate straight to the handlers. Redaction therefore lives on every handler.
    _install(root)
    for handler in root.handlers:
        _install(handler)
    for name in SERVER_LOGGERS:
        for handler in logging.getLogger(name).handlers:
            _install(handler)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
