import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, Injector, OnInit, afterNextRender, computed, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { Subject, Subscription, debounceTime, timer } from 'rxjs';
import {
  LucideArrowLeft,
  LucideMail,
  LucideMessageSquare,
  LucidePhone,
  LucideRefreshCw,
  LucideSearch
} from '@lucide/angular';
import { Conversation, ConversationControl, ConversationCursor, ConversationMessage, PendingReply } from '@domains/conversations/domain/conversation.model';
import { ConversationsApiService } from '@domains/conversations/data-access/conversations-api.service';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AgentsApiService } from '@domains/agents/data-access';
import { AgentProfile } from '@domains/agents/domain';
import { AgentHandoffItem } from '@domains/conversations/domain/conversation.model';

type ChatStatus = 'new' | 'active' | 'waiting' | 'closed';
type LeadStatus = 'cold' | 'warm' | 'hot' | 'converted';

interface ChatContact {
  id: number;
  name: string;
  lastMessage: string;
  timestamp: string;
  status: ChatStatus;
  channel: 'whatsapp' | 'email' | 'web';
  leadStatus: LeadStatus;
  requiresHuman: boolean;
  unread: number;
}

interface Message {
  id: number;
  sender: 'user' | 'agent';
  text: string;
  timestamp: string;
  deliveryLabel?: string;
  deliveryFailure?: string;
}

interface Thread {
  loading: boolean;
  error: boolean;
  hasOlder: boolean;
  messages: Message[];
  pendingReplies: Partial<Record<number, PendingReply['status']>>;
}

const deliveryLabels = {
  unknown: 'Entrega desconocida', received: 'Entrega desconocida', sent: 'Enviado',
  failed: 'Falló el envío', delivered: 'Entregado', read: 'Leído'
};
const deliveryFailures = {
  provider_rejected: 'WhatsApp rechazó el envío.',
  account_restricted: 'WhatsApp restringió el envío desde esta cuenta.',
  connection_invalid: 'WhatsApp rechazó la sesión. Revisa la conexión.'
};

@Component({
  selector: 'kronflow-chats-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    LucideArrowLeft,
    LucideMail,
    LucideMessageSquare,
    LucidePhone,
    LucideRefreshCw,
    LucideSearch
  ],
  templateUrl: './chats-page.component.html',
  styleUrl: './chats-page.component.css'
})
export class ChatsPageComponent implements OnInit {
  private readonly operational = inject(ConversationsApiService);
  private readonly auth = inject(AuthService);
  private readonly injector = inject(Injector);
  private readonly destroyRef = inject(DestroyRef);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly backButton = viewChild<ElementRef<HTMLButtonElement>>('backButton');
  private readonly filtersChanged = new Subject<void>();
  private readonly readThrough = new Map<number, number>();
  private listRequest?: Subscription;
  private paged = false;

  readonly searchQuery = signal('');
  readonly filterStatus = signal('all');
  readonly contactFilter = signal<number | undefined>(undefined);
  readonly selectedChatId = signal<number | null>(null);
  private readonly selectedContact = signal<ChatContact | null>(null);
  readonly selectedChat = computed(() => this.chats().find((chat) => chat.id === this.selectedChatId()) ?? this.selectedContact());
  readonly nextCursor = signal<ConversationCursor | null>(null);
  readonly isLoading = signal(false);
  readonly loadError = signal('');
  readonly chats = signal<ChatContact[]>([]);
  readonly threads = signal<Partial<Record<number, Thread>>>({});
  readonly controlState = signal<ConversationControl | null>(null);
  readonly controlBusy = signal(false);
  readonly controlNotice = signal<{ error: boolean; text: string } | null>(null);
  readonly replyDraft = signal('');
  readonly agents = signal<AgentProfile[]>([]);
  readonly publishedAgents = computed(() => this.agents().filter((a) => a.status === 'active' && a.active_revision_id !== null));
  readonly agentHandoffs = signal<AgentHandoffItem[]>([]);
  readonly handoffBusy = signal(false);
  readonly handoffNotice = signal<{ error: boolean; text: string } | null>(null);
  private readonly agentsApi = inject(AgentsApiService);
  readonly canManageCrm = computed(() => this.auth.hasPermission('crm.manage'));
  readonly controlModeLabels: Record<ConversationControl['mode'], string> = {
    ai_active: 'IA activa',
    waiting_human: 'Esperando humano',
    human_active: 'En atención humana',
    resolved: 'Resuelta'
  };
  readonly pendingReplyLabels = {
    queued: 'Respuesta en cola',
    sending: 'Enviando respuesta',
    unknown: 'Resultado del envío desconocido',
    not_sent: 'Respuesta pendiente de reprogramar'
  };

  readonly statuses = [
    { id: 'all', label: 'Todas' },
    { id: 'new', label: 'Nuevas' },
    { id: 'active', label: 'Activas' },
    { id: 'waiting', label: 'Necesitan atención' },
    { id: 'closed', label: 'Cerradas' }
  ];

  ngOnInit(): void {
    const params = this.route.snapshot.queryParamMap;
    const contactId = Number(params.get('contact_id'));
    if (Number.isSafeInteger(contactId) && contactId > 0) this.contactFilter.set(contactId);
    const status = this.statuses.find((item) => item.id === params.get('status'));
    if (status) this.filterStatus.set(status.id);
    const requested = Number(params.get('conversation'));
    if (Number.isSafeInteger(requested) && requested > 0) this.openDeepLink(requested);
    this.filtersChanged.pipe(debounceTime(250), takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this.loadConversations());
    this.loadConversations();
    this.loadAgents();
    timer(10000, 10000).pipe(takeUntilDestroyed(this.destroyRef)).subscribe(() => {
      if (document.hidden) return;
      if (!this.paged && !this.isLoading()) this.loadConversations();
      const selected = this.selectedChatId();
      if (selected !== null) this.loadThread(selected);
    });
  }

  refresh(): void {
    this.loadConversations();
    this.loadAgents();
    const selected = this.selectedChatId();
    if (selected !== null) this.loadThread(selected);
  }

  loadConversations(append = false): void {
    const cursor = append ? this.nextCursor() : null;
    if (append && (!cursor || this.isLoading())) return;
    this.listRequest?.unsubscribe();
    this.isLoading.set(true);
    this.loadError.set('');
    this.listRequest = this.operational.listConversations({
      limit: 40,
      q: this.searchQuery().trim() || undefined,
      status: this.filterStatus() === 'all' ? undefined : this.filterStatus(),
      contact_id: this.contactFilter(),
      ...cursor
    }).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (response) => {
        const contacts = new Map((append ? this.chats() : []).map((chat) => [chat.id, chat]));
        for (const item of response.items) contacts.set(item.id, this.toChatContact(item));
        const selected = this.selectedChatId();
        const updatedContact = selected === null ? undefined : contacts.get(selected);
        if (updatedContact) this.selectedContact.set(updatedContact);
        this.chats.set([...contacts.values()]);
        this.nextCursor.set(response.next_cursor ?? null);
        this.paged = append;
        this.isLoading.set(false);
      },
      error: (error) => {
        this.loadError.set(this.operationalErrorMessage(error));
        this.isLoading.set(false);
      }
    });
  }

  select(chatId: number, trigger?: HTMLButtonElement): void {
    this.selectedContact.set(this.chats().find((chat) => chat.id === chatId) ?? null);
    this.selectedChatId.set(chatId);
    if (trigger) {
      afterNextRender(() => {
        if (!trigger.getClientRects().length) {
          this.backButton()?.nativeElement.focus();
        }
      }, { injector: this.injector });
    }
    this.loadThread(chatId);
    this.loadControl(chatId);
    this.loadAgentHandoffs(chatId);
  }

  loadControl(chatId: number): void {
    this.controlState.set(null);
    this.controlNotice.set(null);
    this.operational.getControl(chatId).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (ctrl) => {
        if (this.selectedChatId() === chatId) this.controlState.set(ctrl);
      },
      error: () => undefined
    });
  }

  claimActiveConversation(): void {
    const ctrl = this.controlState();
    if (!ctrl || this.controlBusy()) return;
    this.controlBusy.set(true);
    this.controlNotice.set(null);
    this.operational.claimConversation(ctrl.conversation_id, ctrl.control_version).pipe(
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: (updated) => {
        this.controlState.set(updated);
        this.controlBusy.set(false);
        this.controlNotice.set({ error: false, text: 'Conversación reclamada. La IA quedó pausada para este hilo.' });
      },
      error: (err: HttpErrorResponse) => {
        this.controlBusy.set(false);
        this.controlNotice.set({
          error: true,
          text: err.status === 409 ? 'El estado cambió en otra sesión. Recargando control…' : 'No pudimos reclamar la conversación.'
        });
        if (err.status === 409) this.loadControl(ctrl.conversation_id);
      }
    });
  }

  sendReply(): void {
    const ctrl = this.controlState();
    const body = this.replyDraft().trim();
    if (!ctrl || !body || this.controlBusy()) return;
    this.controlBusy.set(true);
    this.controlNotice.set(null);
    const key = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `msg-${Date.now()}`;
    this.operational.sendHumanReply(ctrl.conversation_id, body, key).pipe(
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: () => {
        this.replyDraft.set('');
        this.controlBusy.set(false);
        this.controlNotice.set({ error: false, text: 'Respuesta encolada en el outbox.' });
        this.loadThread(ctrl.conversation_id);
      },
      error: (err: HttpErrorResponse) => {
        this.controlBusy.set(false);
        this.controlNotice.set({
          error: true,
          text: err.status === 403 ? 'Solo el responsable asignado o un supervisor puede responder.' : 'No pudimos encolar la respuesta.'
        });
      }
    });
  }

  returnActiveToAi(): void {
    const ctrl = this.controlState();
    if (!ctrl || this.controlBusy()) return;
    this.controlBusy.set(true);
    this.controlNotice.set(null);
    this.operational.returnToAi(ctrl.conversation_id, ctrl.control_version).pipe(
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: (updated) => {
        this.controlState.set(updated);
        this.controlBusy.set(false);
        this.controlNotice.set({ error: false, text: 'Control devuelto a la IA.' });
      },
      error: (err: HttpErrorResponse) => {
        this.controlBusy.set(false);
        this.controlNotice.set({
          error: true,
          text: err.status === 409 ? 'Verifica que la IA y el consentimiento estén activos.' : 'No pudimos devolver el control.'
        });
      }
    });
  }

  resolveActiveConversation(): void {
    const ctrl = this.controlState();
    if (!ctrl || this.controlBusy()) return;
    this.controlBusy.set(true);
    this.controlNotice.set(null);
    this.operational.resolveConversation(ctrl.conversation_id, ctrl.control_version, 'Atención completada').pipe(
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: (updated) => {
        this.controlState.set(updated);
        this.controlBusy.set(false);
        this.controlNotice.set({ error: false, text: 'Conversación resuelta.' });
      },
      error: () => {
        this.controlBusy.set(false);
        this.controlNotice.set({ error: true, text: 'No pudimos resolver la conversación.' });
      }
    });
  }

  loadThread(chatId: number, older = false): void {
    const current = this.threads()[chatId] ?? {
      loading: false, error: false, hasOlder: false, messages: [], pendingReplies: {}
    };
    if (current.loading) return;
    const beforeId = older ? current.messages[0]?.id : undefined;
    if (older && beforeId === undefined) return;
    this.threads.update((threads) => ({ ...threads, [chatId]: { ...current, loading: true, error: false } }));
    this.operational.listMessages(chatId, beforeId).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (response) => {
        const oldestReceived = response.items.at(-1)?.id;
        const missedPage = !older && oldestReceived !== undefined && current.messages.length > 0
          && oldestReceived > current.messages[current.messages.length - 1].id;
        const messages = new Map((missedPage ? [] : current.messages).map((message) => [message.id, message]));
        for (const item of response.items) messages.set(item.id, this.toMessage(item));
        this.threads.update((threads) => ({
          ...threads,
          [chatId]: {
            loading: false,
            error: false,
            hasOlder: response.total > (older ? response.items.length : messages.size),
            messages: [...messages.values()].sort((a, b) => a.id - b.id),
            pendingReplies: older ? current.pendingReplies : Object.fromEntries(
              (response.pending_replies ?? []).map((reply) => [reply.inbound_message_id, reply.status])
            )
          }
        }));
        if (!older && this.selectedChatId() === chatId) {
          const newest = response.items[0]?.id;
          if (newest !== undefined) {
            afterNextRender(() => this.markVisibleThreadRead(chatId, newest), { injector: this.injector });
          }
        }
      },
      error: () => {
        this.threads.update((threads) => ({ ...threads, [chatId]: { ...current, loading: false, error: true } }));
      }
    });
  }

  loadAgents(): void {
    this.agentsApi.listAgents().pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (list) => this.agents.set(list),
      error: () => undefined
    });
  }

  loadAgentHandoffs(chatId: number): void {
    this.agentHandoffs.set([]);
    this.handoffNotice.set(null);
    this.operational.listAgentHandoffs(chatId).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (items) => {
        if (this.selectedChatId() === chatId) this.agentHandoffs.set(items);
      },
      error: () => undefined
    });
  }

  handoffToSpecialist(agentIdRaw: string, reasonRaw: string): void {
    const chatId = this.selectedChatId();
    const targetId = Number(agentIdRaw);
    const reason = reasonRaw.trim() || 'specialist_handoff';
    if (!chatId || !Number.isSafeInteger(targetId) || targetId < 1 || this.handoffBusy()) return;
    this.handoffBusy.set(true);
    this.handoffNotice.set(null);
    this.operational.handoffToAgent(chatId, { target_agent_id: targetId, reason }).pipe(
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: (hop) => {
        this.handoffBusy.set(false);
        this.agentHandoffs.update((items) => [...items, hop]);
        this.handoffNotice.set({ error: false, text: `Traspaso #${hop.hop_number} registrado.` });
      },
      error: (err: HttpErrorResponse) => {
        this.handoffBusy.set(false);
        const text = err.status === 409
          ? 'Límite de saltos entre agentes alcanzado; escalado a revisión humana.'
          : 'No pudimos registrar el traspaso de especialista.';
        this.handoffNotice.set({ error: true, text });
        if (err.status === 409) this.loadControl(chatId);
      }
    });
  }

  closeThread(): void {
    const chatId = this.selectedChatId();
    this.selectedChatId.set(null);
    this.selectedContact.set(null);
    afterNextRender(() => {
      const trigger = document.getElementById(`conversation-${chatId}`);
      (trigger ?? document.getElementById('conversation-search'))?.focus();
    }, { injector: this.injector });
  }

  clearFilters(): void {
    const params = this.route.snapshot.queryParamMap;
    if (params.has('contact_id') || params.has('status')) {
      void this.router.navigate([], {
        relativeTo: this.route, queryParams: { contact_id: null, status: null }, queryParamsHandling: 'merge', replaceUrl: true
      });
    }
    this.searchQuery.set('');
    this.filterStatus.set('all');
    this.contactFilter.set(undefined);
    this.reloadFilters();
  }

  searchFor(query: string): void {
    this.searchQuery.set(query);
    this.reloadFilters();
  }

  filterBy(status: string): void {
    if (this.filterStatus() === status) return;
    this.filterStatus.set(status);
    this.reloadFilters();
  }

  private reloadFilters(): void {
    this.listRequest?.unsubscribe();
    this.chats.set([]);
    this.nextCursor.set(null);
    this.paged = false;
    this.isLoading.set(true);
    this.loadError.set('');
    this.filtersChanged.next();
  }

  private openDeepLink(chatId: number): void {
    this.selectedChatId.set(chatId);
    this.operational.getConversation(chatId).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: (conversation) => {
        if (this.selectedChatId() !== chatId) return;
        this.selectedContact.set(this.toChatContact(conversation));
        this.loadThread(chatId);
        this.loadControl(chatId);
        this.loadAgentHandoffs(chatId);
      },
      error: () => {
        if (this.selectedChatId() === chatId) this.selectedChatId.set(null);
      }
    });
  }

  private markVisibleThreadRead(chatId: number, through: number): void {
    if (this.selectedChatId() !== chatId || document.hidden || !this.auth.hasPermission('crm.manage')
        || (this.readThrough.get(chatId) ?? 0) >= through) return;
    this.readThrough.set(chatId, through);
    this.operational.markRead(chatId, through).pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: ({ no_leidos }) => {
        if (this.readThrough.get(chatId) !== through) return;
        this.chats.update((chats) => chats.map((chat) => chat.id === chatId ? { ...chat, unread: no_leidos } : chat));
        const selected = this.selectedContact();
        if (selected?.id === chatId) this.selectedContact.set({ ...selected, unread: no_leidos });
      },
      error: () => {
        if (this.readThrough.get(chatId) === through) this.readThrough.delete(chatId);
      }
    });
  }

  channelLabel(channel: ChatContact['channel']): string {
    return channel === 'web' ? 'Chat web' : channel === 'email' ? 'Correo' : 'WhatsApp';
  }

  statusLabel(status: ChatStatus): string {
    return { new: 'Nuevo', active: 'Activo', waiting: 'Esperando', closed: 'Cerrado' }[status];
  }

  leadLabel(status: LeadStatus): string {
    return { cold: 'Frío', warm: 'Tibio', hot: 'Caliente', converted: 'Convertido' }[status];
  }

  statusClass(status: ChatStatus): string {
    return status === 'new' ? 'badge-info' : status === 'active' ? 'badge-success' : status === 'waiting' ? 'badge-warning' : 'badge-primary';
  }

  leadClass(status: LeadStatus): string {
    return status === 'hot' ? 'badge-danger' : status === 'converted' ? 'badge-success' : status === 'warm' ? 'badge-warning' : 'badge-info';
  }

  private toChatContact(conversation: Conversation): ChatContact {
    return {
      id: conversation.id,
      name: conversation.lead_name || conversation.lead_phone || 'Contacto sin nombre',
      lastMessage: conversation.last_message || 'Sin mensajes registrados',
      timestamp: this.formatRelative(conversation.last_message_at || conversation.updated_at),
      status: this.mapConversationStatus(conversation),
      channel: this.mapChannel(conversation.channel),
      leadStatus: this.mapLeadStatus(conversation.temperature),
      requiresHuman: conversation.requires_human,
      unread: conversation.no_leidos ?? 0
    };
  }

  private toMessage(message: ConversationMessage): Message {
    const outbound = message.sender_type !== 'lead';
    return {
      id: message.id,
      sender: outbound ? 'agent' : 'user',
      text: message.body,
      timestamp: this.formatTime(message.sent_at),
      deliveryLabel: outbound ? deliveryLabels[message.delivery_status ?? 'unknown'] : undefined,
      deliveryFailure: outbound && message.delivery_failure_reason
        ? deliveryFailures[message.delivery_failure_reason] : undefined
    };
  }

  private mapConversationStatus(conversation: Conversation): ChatStatus {
    if (conversation.requires_human) {
      return 'waiting';
    }
    if (conversation.status === 'closed') {
      return 'closed';
    }
    if (conversation.status === 'new') {
      return 'new';
    }
    return 'active';
  }

  private mapLeadStatus(status: string | null): LeadStatus {
    if (status === 'hot') {
      return 'hot';
    }
    if (status === 'warm') {
      return 'warm';
    }
    if (status === 'converted') {
      return 'converted';
    }
    return 'cold';
  }

  private mapChannel(channel: string): ChatContact['channel'] {
    return channel === 'email' ? 'email' : channel === 'web' || channel === 'webchat' ? 'web' : 'whatsapp';
  }

  private formatTime(value: string): string {
    return new Intl.DateTimeFormat('es-CL', { hour: '2-digit', minute: '2-digit' }).format(new Date(value));
  }

  private formatRelative(value: string): string {
    const date = new Date(value);
    const diffMinutes = Math.max(0, Math.round((Date.now() - date.getTime()) / 60000));
    if (diffMinutes < 1) {
      return 'Ahora';
    }
    if (diffMinutes < 60) {
      return `Hace ${diffMinutes} min`;
    }
    const diffHours = Math.round(diffMinutes / 60);
    if (diffHours < 24) {
      return `Hace ${diffHours} h`;
    }
    return new Intl.DateTimeFormat('es-CL', { day: '2-digit', month: 'short' }).format(date);
  }

  private operationalErrorMessage(error: unknown): string {
    if (!(error instanceof HttpErrorResponse)) {
      return 'No pudimos cargar las conversaciones.';
    }
    if (error.status === 401) {
      return 'Tu sesión expiró. Vuelve a iniciar sesión.';
    }
    if (error.status === 403) {
      return 'Tu espacio de trabajo tiene el acceso suspendido o pendiente.';
    }
    if (error.status === 404) {
      return 'Tu espacio de trabajo aún está pendiente de configuración.';
    }
    return 'No pudimos cargar las conversaciones.';
  }
}
