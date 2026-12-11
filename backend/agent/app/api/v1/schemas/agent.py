from typing import Any, Literal

from pydantic import BaseModel, Field


Channel = Literal["whatsapp", "instagram", "facebook", "tiktok", "webchat", "email", "voice", "other"]
MessageType = Literal["text", "audio", "image", "file"]
ActionType = Literal[
    "create_lead",
    "schedule_meeting",
    "send_email",
    "handoff_human",
    "create_ticket",
    "crm.contact.rename",
    "crm.lead.update_stage",
    "crm.opportunity.add_note",
    "crm.conversation.request_handoff",
    "none",
]
NextStep = Literal["continue_conversation", "wait_user", "handoff", "close"]


# Bounds follow the local conversation columns (180/60 chars) and keep one turn far below
# the JSON body limit; a channel message longer than MAX_MESSAGE_CHARS is not a chat turn.
MAX_MESSAGE_CHARS = 16_000


class CustomerPayload(BaseModel):
    external_id: str = Field(min_length=1, max_length=180)
    name: str | None = Field(default=None, max_length=180)
    phone: str | None = Field(default=None, max_length=60)
    email: str | None = Field(default=None, max_length=180)


class MessagePayload(BaseModel):
    type: MessageType = "text"
    # Media turns may arrive with only attachments, so empty text stays valid.
    content: str = Field(max_length=MAX_MESSAGE_CHARS)
    attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=20)


class MessageMetadata(BaseModel):
    timestamp: str | None = Field(default=None, max_length=64)
    source_url: str | None = Field(default=None, max_length=2048)
    campaign_id: str | None = Field(default=None, max_length=120)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class AgentMessageRequest(BaseModel):
    tenant_id: str | None = Field(default=None, max_length=32)
    channel: Channel
    conversation_id: str = Field(min_length=1, max_length=180)
    customer: CustomerPayload
    message: MessagePayload
    metadata: MessageMetadata = Field(default_factory=MessageMetadata)
    agent_id: int | None = Field(default=None, ge=1)
    agent_revision_id: int | None = Field(default=None, ge=1)


class ReplyPayload(BaseModel):
    type: Literal["text"] = "text"
    content: str


class AgentActionPayload(BaseModel):
    type: ActionType
    payload: dict[str, Any] = Field(default_factory=dict)


class SourcePayload(BaseModel):
    source_id: str
    document_id: str | None = None
    chunk_id: str | None = None
    title: str
    score: float
    page: int | None = None
    uri: str | None = None


AI_DISCLOSURE_NOTICE = (
    "Estás interactuando con un asistente automatizado de Inteligencia Artificial (EU AI Act Art. 50). "
    "Puedes solicitar atención humana en cualquier momento."
)


class AgentMessageResponse(BaseModel):
    tenant_id: str
    conversation_id: str
    reply: ReplyPayload
    actions: list[AgentActionPayload]
    requires_human: bool
    confidence: float
    sources: list[SourcePayload]
    next_step: NextStep
    agent_id: int | None = None
    agent_revision_id: int | None = None
    ai_disclosure: str = AI_DISCLOSURE_NOTICE
