import re

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
SENDER_KEY_PATTERN = r"^[a-z0-9][a-z0-9_-]*$"
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]+$"
MAX_RECIPIENTS = 20
MAX_BODY_CHARS = 200_000


def _reject_control_chars(value: str) -> str:
    # CR/LF would allow header injection; other control characters have no place in a subject.
    if _CONTROL_CHARS.search(value):
        raise ValueError("El asunto contiene caracteres no permitidos.")
    return value


def _dedupe_recipients(values: list[str]) -> list[str]:
    seen: set[str] = set()
    unique = []
    for value in values:
        folded = str(value).lower()
        if folded not in seen:
            seen.add(folded)
            unique.append(value)
    return unique


class EmailSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sender_key: str = Field(min_length=2, max_length=80, pattern=SENDER_KEY_PATTERN)
    to: list[EmailStr] = Field(min_length=1, max_length=MAX_RECIPIENTS)
    subject: str = Field(min_length=1, max_length=240)
    html: str | None = Field(default=None, max_length=MAX_BODY_CHARS)
    text: str | None = Field(default=None, max_length=MAX_BODY_CHARS)
    reply_to: EmailStr | None = None
    idempotency_key: str = Field(min_length=8, max_length=200, pattern=IDEMPOTENCY_KEY_PATTERN)

    @field_validator("subject")
    @classmethod
    def reject_header_injection(cls, value: str):
        return _reject_control_chars(value)

    @field_validator("to")
    @classmethod
    def dedupe_recipients(cls, value: list[str]):
        return _dedupe_recipients(value)

    @model_validator(mode="after")
    def require_content(self):
        if not self.html and not self.text:
            raise ValueError("Debe proporcionarse html o text.")
        return self


class EmailSendResponse(BaseModel):
    success: bool
    status: str
    message_id: str | None
    # Unique recipients after case-insensitive de-duplication.
    recipients: int
    provider: str
    # True when the result was replayed from an earlier request with the same idempotency_key.
    duplicate: bool = False


class LegacyMailRequest(BaseModel):
    """Transitional camelCase shape of the retired SMTP gateway; no credentials accepted."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, str_strip_whitespace=True)

    sender_key: str = Field(alias="senderKey", min_length=2, max_length=80, pattern=SENDER_KEY_PATTERN)
    to: list[EmailStr] = Field(min_length=1, max_length=MAX_RECIPIENTS)
    subject: str = Field(min_length=1, max_length=240)
    html: str | None = Field(default=None, alias="attachedHtml", max_length=MAX_BODY_CHARS)
    text: str | None = Field(default=None, max_length=MAX_BODY_CHARS)
    reply_to: EmailStr | None = Field(default=None, alias="replyTo")
    idempotency_key: str = Field(alias="idempotencyKey", min_length=8, max_length=200, pattern=IDEMPOTENCY_KEY_PATTERN)

    @field_validator("to", mode="before")
    @classmethod
    def normalize_recipient(cls, value):
        return [value] if isinstance(value, str) else value

    @field_validator("reply_to", mode="before")
    @classmethod
    def normalize_reply_to(cls, value):
        return None if value == "" else value

    @field_validator("subject")
    @classmethod
    def reject_header_injection(cls, value: str):
        return _reject_control_chars(value)

    @model_validator(mode="after")
    def require_content(self):
        if not self.html and not self.text:
            raise ValueError("Debe proporcionarse attachedHtml o text.")
        return self

    def to_send_request(self) -> EmailSendRequest:
        return EmailSendRequest(
            sender_key=self.sender_key,
            to=self.to,
            subject=self.subject,
            html=self.html,
            text=self.text,
            reply_to=self.reply_to,
            idempotency_key=self.idempotency_key,
        )


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    detail: ErrorDetail
