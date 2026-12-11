import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas.agent import AgentMessageRequest, AgentMessageResponse
from app.application.orchestration.agent_runtime import process_agent_message, process_stateless_agent_message
from app.core.config import get_settings
from app.core.database import get_db
from app.core.tenant import TenantContext, require_local_persistence, resolve_conversation_reader, resolve_tenant
from app.infrastructure.operational_context import operational_context_client
from app.models.conversation import ConversationMessage, ConversationSession

router = APIRouter(prefix="/api/v1/agent", tags=["Agent Runtime"])


def _assert_payload_tenant(payload_tenant_id: str | None, tenant: TenantContext) -> None:
    if payload_tenant_id and payload_tenant_id != tenant.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Payload tenant does not match authenticated tenant")


@router.post("/messages", response_model=AgentMessageResponse)
def receive_message(payload: AgentMessageRequest, tenant: TenantContext = Depends(resolve_tenant), db: Session = Depends(get_db)):
    _assert_payload_tenant(payload.tenant_id, tenant)
    if get_settings().persistence_mode == "operational":
        return process_stateless_agent_message(tenant.tenant_id, payload, is_simulation=False)
    return process_agent_message(db, tenant.tenant_id, payload)


@router.post("/simulate", response_model=AgentMessageResponse)
def simulate_message(payload: AgentMessageRequest, tenant: TenantContext = Depends(resolve_tenant), db: Session = Depends(get_db)):
    _assert_payload_tenant(payload.tenant_id, tenant)
    if get_settings().persistence_mode == "operational":
        return process_stateless_agent_message(tenant.tenant_id, payload, is_simulation=True)
    return process_agent_message(db, tenant.tenant_id, payload)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, tenant: TenantContext = Depends(resolve_conversation_reader), db: Session = Depends(get_db)):
    require_local_persistence()
    conversation = db.scalar(select(ConversationSession).where(ConversationSession.tenant_id == tenant.tenant_id, ConversationSession.external_conversation_id == conversation_id))
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"id": conversation.id, "conversation_id": conversation.external_conversation_id, "channel": conversation.channel, "requires_human": conversation.requires_human, "status": conversation.status}


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(conversation_id: str, tenant: TenantContext = Depends(resolve_conversation_reader), db: Session = Depends(get_db)):
    require_local_persistence()
    conversation = db.scalar(select(ConversationSession).where(ConversationSession.tenant_id == tenant.tenant_id, ConversationSession.external_conversation_id == conversation_id))
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    messages = db.scalars(select(ConversationMessage).where(ConversationMessage.tenant_id == tenant.tenant_id, ConversationMessage.conversation_id == conversation.id).order_by(ConversationMessage.id)).all()
    return [{"sender_type": msg.sender_type, "message_type": msg.message_type, "content": msg.content, "attachments": msg.attachments} for msg in messages]


def _require_shared_token(presented: str, expected: str, label: str) -> None:
    if not expected or not hmac.compare_digest(presented.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail=f"Invalid {label} credentials")


def _internal_turn(tenant_id: int, payload: AgentMessageRequest, db: Session) -> AgentMessageResponse:
    tenant = TenantContext(tenant_id=str(tenant_id))
    _assert_payload_tenant(payload.tenant_id, tenant)
    if get_settings().persistence_mode == "operational":
        operational_context_client.require_active_workspace(tenant.tenant_id)
        return process_stateless_agent_message(tenant.tenant_id, payload)
    return process_agent_message(db, tenant.tenant_id, payload)


@router.post("/internal/whatsapp/{tenant_id}", response_model=AgentMessageResponse, include_in_schema=False)
def whatsapp_message(
    payload: AgentMessageRequest,
    tenant_id: int = Path(ge=1),
    token: str = Header(default="", alias="X-Baileys-Token"),
    db: Session = Depends(get_db),
):
    _require_shared_token(token, get_settings().baileys_internal_token, "Baileys")
    if payload.channel != "whatsapp":
        raise HTTPException(status_code=422, detail="Expected a WhatsApp message")
    return _internal_turn(tenant_id, payload, db)


@router.post("/internal/tenants/{tenant_id}/messages", response_model=AgentMessageResponse, include_in_schema=False)
def internal_channel_message(
    payload: AgentMessageRequest,
    tenant_id: int = Path(ge=1),
    token: str = Header(default="", alias="X-Internal-Token"),
    db: Session = Depends(get_db),
):
    """Live turn for channels Operational hosts itself (webchat). Never reachable from browsers:
    the shared internal token is only known to backend services."""
    _require_shared_token(token, get_settings().internal_token, "internal")
    return _internal_turn(tenant_id, payload, db)
