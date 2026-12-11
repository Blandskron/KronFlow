import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, catchError, forkJoin, map, of } from 'rxjs';
import { classifyHttpError } from '@core/utils/http-error';
import { AnalyticsApiService } from '@domains/analytics/data-access/analytics-api.service';
import type { AnalyticsSummary } from '@domains/analytics/domain/analytics.model';
import { AgentCoreService } from '@domains/agents/data-access/agent-core.service';
import type { BusinessContextStatus } from '@domains/agents/domain/agent-core.model';
import { ConversationsApiService } from '@domains/conversations/data-access/conversations-api.service';
import type { Conversation } from '@domains/conversations/domain/conversation.model';
import type { ViewState } from '@shared/ui/state-view.component';

type Outcome<T> = { ok: true; value: T } | { ok: false; kind: ReturnType<typeof classifyHttpError> };

function settle<T>(source: Observable<T>): Observable<Outcome<T>> {
  return source.pipe(
    map((value) => ({ ok: true as const, value })),
    catchError((error: unknown) => of({ ok: false as const, kind: classifyHttpError(error) }))
  );
}

/**
 * Application-layer store for the workspace home. Combines three independent sources and keeps
 * partial results: one failing service never blanks the whole dashboard.
 * Provide it at component level (`providers: [WorkspaceOverviewStore]`).
 */
@Injectable()
export class WorkspaceOverviewStore {
  private readonly analytics = inject(AnalyticsApiService);
  private readonly agentCore = inject(AgentCoreService);
  private readonly conversations = inject(ConversationsApiService);

  readonly summary = signal<AnalyticsSummary | null>(null);
  readonly context = signal<BusinessContextStatus | null>(null);
  readonly attention = signal<Conversation[]>([]);
  readonly loading = signal(true);
  readonly summaryState = signal<ViewState>('loading');
  readonly contextState = signal<ViewState>('loading');
  readonly attentionState = signal<ViewState>('loading');

  /** Onboarding checklist derived from real state, never from assumptions. */
  readonly checklist = computed(() => {
    const context = this.context();
    const summary = this.summary();
    return [
      { id: 'context', label: 'Cargar contexto empresarial', done: (context?.active_documents_count ?? 0) > 0, link: '/app/business-context' },
      { id: 'channel', label: 'Recibir la primera conversación', done: (summary?.messages_last_7_days ?? 0) > 0, link: '/app/whatsapp' },
      { id: 'leads', label: 'Registrar el primer lead', done: (summary?.total_leads ?? 0) > 0, link: '/app/contacts/new' }
    ];
  });

  load(): void {
    this.loading.set(true);
    forkJoin({
      summary: settle(this.analytics.analyticsSummary()),
      context: settle(this.agentCore.getBusinessContextStatus()),
      attention: settle(this.conversations.listConversations({ requires_human: true, limit: 5 }))
    }).subscribe(({ summary, context, attention }) => {
      if (summary.ok) this.summary.set(summary.value);
      this.summaryState.set(summary.ok ? 'ready' : this.stateFor(summary.kind));
      if (context.ok) this.context.set(context.value);
      this.contextState.set(context.ok ? 'ready' : this.stateFor(context.kind));
      if (attention.ok) this.attention.set(attention.value.items);
      this.attentionState.set(attention.ok ? (attention.value.items.length ? 'ready' : 'empty') : this.stateFor(attention.kind));
      this.loading.set(false);
    });
  }

  private stateFor(kind: ReturnType<typeof classifyHttpError>): ViewState {
    if (kind === 'forbidden') return 'forbidden';
    if (kind === 'offline') return 'offline';
    return 'error';
  }
}
