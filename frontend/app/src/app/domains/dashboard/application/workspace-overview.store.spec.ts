import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { AnalyticsApiService } from '@domains/analytics/data-access/analytics-api.service';
import { AgentCoreService } from '@domains/agents/data-access/agent-core.service';
import { ConversationsApiService } from '@domains/conversations/data-access/conversations-api.service';
import { WorkspaceOverviewStore } from './workspace-overview.store';

describe('WorkspaceOverviewStore', () => {
  function setup(overrides: { summary?: unknown; context?: unknown; attention?: unknown } = {}) {
    TestBed.configureTestingModule({
      providers: [
        WorkspaceOverviewStore,
        { provide: AnalyticsApiService, useValue: { analyticsSummary: () => overrides.summary ?? of({ total_leads: 3, messages_last_7_days: 0 }) } },
        { provide: AgentCoreService, useValue: { getBusinessContextStatus: () => overrides.context ?? of({ active_documents_count: 2 }) } },
        { provide: ConversationsApiService, useValue: { listConversations: () => overrides.attention ?? of({ items: [], total: 0, limit: 5, offset: 0 }) } }
      ]
    });
    const store = TestBed.inject(WorkspaceOverviewStore);
    store.load();
    return store;
  }

  it('derives the onboarding checklist from real data', () => {
    const store = setup();
    expect(store.checklist().map((item) => item.done)).toEqual([true, false, true]);
    expect(store.attentionState()).toBe('empty');
    expect(store.loading()).toBe(false);
  });

  it('keeps partial results when one source fails', () => {
    const store = setup({ context: throwError(() => new HttpErrorResponse({ status: 403 })), summary: throwError(() => new HttpErrorResponse({ status: 503 })) });
    expect(store.contextState()).toBe('forbidden');
    expect(store.summaryState()).toBe('error');
    expect(store.attentionState()).toBe('empty');
  });
});
