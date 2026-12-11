from pydantic import BaseModel, Field


class SetupSessionCreate(BaseModel):
    objective: str = Field(default="build_business_context", min_length=1, max_length=300)


class SetupMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class SetupSessionRead(BaseModel):
    session_id: str
    next_question: str


class GeneratedContextRead(BaseModel):
    summary: str
    status: str = "draft"
    document_id: int | None = None
