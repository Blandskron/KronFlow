from pydantic import BaseModel, ConfigDict, Field


class ExternalSession(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    issuer: str = Field(min_length=1, max_length=255)
    subject: str = Field(min_length=1, max_length=255)
    issued_at: float


class ExternalSubject(ExternalSession):
    tenant_id: int = Field(gt=0, lt=2**63)
    # What the BFF signed about the sign-in, and the digest of the access token that it goes with.
    sign_in: str = Field(default="", max_length=200)
    token_digest: str = Field(default="", max_length=64)


class AuthAuthority(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    actor_id: int = Field(gt=0, lt=2**63)
    issued_at: float | None = None
