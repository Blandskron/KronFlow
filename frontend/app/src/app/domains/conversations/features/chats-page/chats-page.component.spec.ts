import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { of } from 'rxjs';
import { vi } from 'vitest';
import { AgentsApiService } from '@domains/agents/data-access';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { ConversationsApiService } from '@domains/conversations/data-access/conversations-api.service';
import { AgentHandoffItem, Conversation, ConversationControl } from '@domains/conversations/domain/conversation.model';
import { ChatsPageComponent } from './chats-page.component';

const timestamp = '2026-11-27T12:00:00Z';
const conversation: Conversation = {
  id: 42,
  lead_id: 7,
  lead_name: 'Test contact',
  lead_phone: '',
  channel: 'web',
  external_thread_id: 'test-thread',
  status: 'active',
  requires_human: true,
  last_message_at: null,
  last_message: null,
  temperature: null,
  created_at: timestamp,
  updated_at: timestamp
};
const control: ConversationControl = {
  conversation_id: conversation.id,
  mode: 'waiting_human',
  owner_user_id: null,
  ai_enabled: true,
  tenant_ai_enabled: true,
  control_version: 1,
  handoff_reason: null,
  resolution_reason: null,
  updated_by: null,
  updated_at: timestamp
};
const handoff: AgentHandoffItem = {
  trace_id: 1,
  conversation_id: conversation.id,
  from_agent_id: 1,
  to_agent_id: 2,
  to_agent_revision_id: 3,
  hop_number: 1,
  reason: 'support',
  shared_summary: '',
  actor_user_id: null,
  created_at: timestamp
};

describe('ChatsPageComponent conversation initialization', () => {
  function openInbox(conversationId?: number) {
    const operational = {
      listConversations: vi.fn<ConversationsApiService['listConversations']>(() => of({
        items: [conversation], total: 1, limit: 40, offset: 0
      })),
      getConversation: vi.fn<ConversationsApiService['getConversation']>(() => of(conversation)),
      listMessages: vi.fn<ConversationsApiService['listMessages']>(() => of({
        items: [], total: 0, limit: 50, offset: 0
      })),
      getControl: vi.fn<ConversationsApiService['getControl']>(() => of(control)),
      listAgentHandoffs: vi.fn<ConversationsApiService['listAgentHandoffs']>(() => of([handoff]))
    };

    TestBed.configureTestingModule({
      imports: [ChatsPageComponent],
      providers: [
        { provide: ConversationsApiService, useValue: operational },
        { provide: AgentsApiService, useValue: { listAgents: () => of([]) } },
        { provide: AuthService, useValue: { hasPermission: () => false } },
        { provide: Router, useValue: { navigate: vi.fn() } },
        {
          provide: ActivatedRoute,
          useValue: {
            snapshot: {
              queryParamMap: convertToParamMap(conversationId === undefined ? {} : {
                conversation: String(conversationId)
              })
            }
          }
        }
      ]
    });
    TestBed.overrideComponent(ChatsPageComponent, { set: { template: '' } });
    const fixture = TestBed.createComponent(ChatsPageComponent);
    fixture.detectChanges();
    return { component: fixture.componentInstance, operational };
  }

  it('loads messages, control and handoffs when selecting a conversation manually', () => {
    const { component, operational } = openInbox();
    component.select(conversation.id);

    expect(operational.listMessages).toHaveBeenCalledWith(conversation.id, undefined);
    expect(component.controlState()).toEqual(control);
    expect(component.agentHandoffs()).toEqual([handoff]);
  });

  it('opens the requested conversation and loads its messages from a deep link', () => {
    const { component, operational } = openInbox(conversation.id);

    expect(operational.getConversation).toHaveBeenCalledWith(conversation.id);
    expect(component.selectedChat()?.id).toBe(conversation.id);
    expect(operational.listMessages).toHaveBeenCalledWith(conversation.id, undefined);
    expect(component.threads()[conversation.id]?.loading).toBe(false);
  });

  it('loads the human control state when opening a conversation from a deep link', () => {
    const { component, operational } = openInbox(conversation.id);

    expect(operational.getControl).toHaveBeenCalledWith(conversation.id);
    expect(component.controlState()).toEqual(control);
  });

  it('loads agent handoffs when opening a conversation from a deep link', () => {
    const { component, operational } = openInbox(conversation.id);

    expect(operational.listAgentHandoffs).toHaveBeenCalledWith(conversation.id);
    expect(component.agentHandoffs()).toEqual([handoff]);
  });
});
