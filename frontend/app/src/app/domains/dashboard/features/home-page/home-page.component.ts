import { ChangeDetectionStrategy, Component, OnInit, computed, inject } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { LucideArrowRight, LucideCheck, LucideCircle, LucideMessageSquare } from '@lucide/angular';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { WorkspaceOverviewStore } from '@domains/dashboard/application/workspace-overview.store';
import { PageHeaderComponent, StateViewComponent } from '@shared/ui';

const contextLabels: Record<string, string> = {
  not_configured: 'Sin configurar',
  pending: 'Pendiente',
  processing: 'Procesando',
  trained: 'Entrenado',
  active: 'Activo',
  error: 'Con errores'
};

@Component({
  selector: 'kronflow-home-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, DatePipe, DecimalPipe, PageHeaderComponent, StateViewComponent, LucideArrowRight, LucideCheck, LucideCircle, LucideMessageSquare],
  providers: [WorkspaceOverviewStore],
  templateUrl: './home-page.component.html',
  styleUrl: './home-page.component.css'
})
export class HomePageComponent implements OnInit {
  private readonly auth = inject(AuthService);
  readonly store = inject(WorkspaceOverviewStore);

  readonly displayName = computed(() => this.auth.displayName());
  readonly tenantName = computed(() => this.auth.currentTenant()?.name || 'Tu empresa');
  readonly pendingSteps = computed(() => this.store.checklist().filter((step) => !step.done).length);
  readonly contextLabel = computed(() => contextLabels[this.store.context()?.agent_status ?? 'not_configured'] ?? 'Sin configurar');
  readonly metrics = computed(() => {
    const summary = this.store.summary();
    return [
      { label: 'Conversaciones abiertas', value: summary?.open_conversations ?? 0, link: '/app/conversations' },
      { label: 'Requieren atención', value: summary?.requires_human ?? 0, link: '/app/conversations', emphasis: (summary?.requires_human ?? 0) > 0 },
      { label: 'Mensajes hoy', value: summary?.messages_today ?? 0, link: '/app/analytics' },
      { label: 'Leads calientes', value: summary?.hot_leads ?? 0, link: '/app/leads', hint: `${summary?.total_leads ?? 0} en total` }
    ];
  });

  ngOnInit(): void {
    this.store.load();
  }
}
