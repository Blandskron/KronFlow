from pydantic import BaseModel, ConfigDict, Field


class ExternalSession(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    issuer: str = Field(min_length=1, max_length=255)
    subject: str = Field(min_length=1, max_length=255)
    issued_at: float


class ExternalSubject(ExternalSession):
    tenant_id: int = Field(gt=0, lt=2**63)
