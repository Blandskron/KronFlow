export type AgentChannel = 'whatsapp' | 'instagram' | 'facebook' | 'tiktok' | 'webchat' | 'email' | 'voice' | 'other';

export interface AgentMessageRequest {
  tenant_id?: string | null;
  channel: AgentChannel;
  conversation_id: string;
  customer: {
    external_id: string;
    name?: string | null;
    phone?: string | null;
    email?: string | null;
  };
  message: {
    type: 'text' | 'audio' | 'image' | 'file';
    content: string;
    attachments: Record<string, unknown>[];
  };
  metadata: {
    timestamp?: string | null;
    source_url?: string | null;
    campaign_id?: string | null;
    raw_payload: Record<string, unknown>;
  };
  agent_id?: number | null;
  agent_revision_id?: number | null;
}

export interface AgentSource {
  source_id: string;
  document_id?: string | null;
  title: string;
  chunk_id?: string | null;
  score: number;
  page?: number | null;
  uri?: string | null;
}

export interface AgentMessageResponse {
  tenant_id: string;
  conversation_id: string;
  reply: {
    type: 'text';
    content: string;
  };
  actions: Array<{
    type:
      | 'create_lead'
      | 'schedule_meeting'
      | 'send_email'
      | 'handoff_human'
      | 'create_ticket'
      | 'crm.contact.rename'
      | 'crm.lead.update_stage'
      | 'crm.opportunity.add_note'
      | 'crm.conversation.request_handoff'
      | 'none';
    payload: Record<string, unknown>;
  }>;
  requires_human: boolean;
  confidence: number;
  sources: AgentSource[];
  next_step: 'continue_conversation' | 'wait_user' | 'handoff' | 'close';
  agent_id?: number | null;
  agent_revision_id?: number | null;
  ai_disclosure?: string;
}

/** Lifecycle states a person may set; processing/error states are assigned by the platform. */
export type WritableDocumentStatus = 'draft' | 'active' | 'deprecated';

export interface ContextDocumentPayload {
  title: string;
  filename: string;
  content: string;
  content_type: string;
  status: WritableDocumentStatus;
  priority: number;
}

export interface DocumentRead {
  id: number;
  tenant_id: string;
  title: string;
  filename: string;
  content_type?: string;
  status: 'draft' | 'active' | 'deprecated';
  priority: number;
  version: number;
  source_type?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  error_message?: string | null;
}

export type BusinessContextAgentStatus = 'not_configured' | 'pending' | 'processing' | 'trained' | 'active' | 'error';

export interface BusinessContextStatus {
  progress_percent: number;
  agent_status: BusinessContextAgentStatus;
  last_updated_at: string | null;
  active_documents_count: number;
  documents: DocumentRead[];
  document_actions?: {
    delete?: boolean;
    patch?: boolean;
    replace?: boolean;
    retry_processing?: boolean;
  };
}

export interface TemplateRead {
  id: number;
  code: string;
  name: string;
  description: string;
  fields: Array<{ name: string; label?: string; hint?: string }>;
  download_options: Array<{
    format: 'docx' | 'pdf';
    template_id: number;
    filename: string;
    media_type: string;
  }>;
}

export interface SetupSessionRead {
  session_id: string;
  next_question: string;
}

export interface GeneratedContextRead {
  summary: string;
  status?: string;
  /** Draft document the assistant saved into the business context, when persistence is available. */
  document_id?: number | null;
}

export interface RuleRead {
  id: number;
  tenant_id: string;
  name: string;
  rule_type: string;
  content: string;
  priority: number;
  is_active: boolean;
}

export interface RuleCreate {
  name: string;
  rule_type: string;
  content: string;
  priority?: number;
  is_active?: boolean;
}

export interface RulePatch {
  name?: string;
  content?: string;
  priority?: number;
  is_active?: boolean;
}

export interface RetrievalTrace {
  id: number;
  tenant_id: string;
  conversation_id: number | null;
  query: string;
  sources: AgentSource[];
  confidence: number;
  created_at?: string;
}

export interface RawTemplateRecord {
  id: number;
  code: string;
  name: string;
  description: string;
  fields?: TemplateRead['fields'];
  format?: 'docx' | 'pdf';
  download_options?: TemplateRead['download_options'];
}

export type AgentActionItem = AgentMessageResponse['actions'][number];
