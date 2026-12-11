from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


# A caller may only choose the lifecycle states a person controls; processing/error states
# are set by the platform. Operational stores titles up to 220 characters.
WritableDocumentStatus = Literal["draft", "active", "deprecated"]
MAX_DOCUMENT_TITLE = 220
MAX_PRIORITY = 10_000


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=MAX_DOCUMENT_TITLE)
    filename: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1, max_length=5_242_880)
    content_type: str = Field(default="text/plain", max_length=128)
    status: WritableDocumentStatus = "active"
    priority: int = Field(default=100, ge=0, le=MAX_PRIORITY)


class DocumentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=MAX_DOCUMENT_TITLE)
    status: WritableDocumentStatus | None = None
    priority: int | None = Field(default=None, ge=0, le=MAX_PRIORITY)


class DocumentRead(BaseModel):
    id: int
    tenant_id: str
    title: str
    filename: str
    content_type: str | None = None
    status: str
    priority: int
    version: int
    source_type: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    error_message: str | None = None

    model_config = {"from_attributes": True}


class BusinessContextStatusRead(BaseModel):
    progress_percent: int
    agent_status: str
    last_updated_at: str | None
    active_documents_count: int
    documents: list[DocumentRead]
    document_actions: dict[str, bool] = Field(default_factory=dict)


class FieldRead(BaseModel):
    id: int
    name: str
    label: str
    field_type: str
    required: bool
    position: int

    model_config = {"from_attributes": True}


class FormRead(BaseModel):
    id: int
    code: str
    name: str
    description: str
    fields: list[FieldRead] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class FormSubmissionCreate(BaseModel):
    payload: dict[str, Any]


class FormSubmissionRead(BaseModel):
    id: int
    tenant_id: str
    form_id: int
    payload: dict[str, Any]

    model_config = {"from_attributes": True}


class TemplateDownloadOptionRead(BaseModel):
    format: str
    template_id: int
    filename: str
    media_type: str


class TemplateRead(BaseModel):
    id: int
    code: str
    name: str
    description: str
    fields: list[dict[str, Any]]
    download_options: list[TemplateDownloadOptionRead]

    model_config = {"from_attributes": True}
