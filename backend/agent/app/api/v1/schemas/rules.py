from pydantic import BaseModel, Field


# Bounds match what the CRM editor accepts and Operational stores (name 160, rule_type 48).
class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    rule_type: str = Field(default="general", min_length=1, max_length=48)
    content: str = Field(min_length=1, max_length=2000)
    priority: int = Field(default=100, ge=0, le=10_000)
    is_active: bool = True


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    priority: int | None = Field(default=None, ge=0, le=10_000)
    is_active: bool | None = None


class RuleRead(BaseModel):
    id: int
    tenant_id: str
    name: str
    rule_type: str
    content: str
    priority: int
    is_active: bool

    model_config = {"from_attributes": True}
