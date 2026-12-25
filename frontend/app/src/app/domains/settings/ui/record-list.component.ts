import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, input, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { classifyHttpError } from '@core/utils/http-error';
import { Page, RecordedEvent } from '@domains/auth/domain/auth.model';
import { StateViewComponent, ViewState } from '@shared/ui';

const LABELS: Readonly<Record<string, string>> = {
  'company.created': 'Empresa creada',
  'company.updated': 'Datos de la empresa editados',
  'company.plan.changed': 'Plan cambiado',
  'company.status.changed': 'Estado de la empresa cambiado',
  'company.key.rotated': 'Clave de los canales renovada',
  'company.purged': 'Empresa eliminada',
  'team.invitation.created': 'Invitación enviada',
  'team.invitation.accepted': 'Invitación aceptada',
  'team.invitation.requested': 'Alguien pidió entrar al equipo',
  'team.invitation.rejected': 'Invitación rechazada',
  'team.invitation.revoked': 'Invitación anulada',
  'team.member.changed': 'Rol o acceso cambiado',
  'team.member.removed': 'Persona retirada del equipo',
  'team.member.erased': 'Persona que eliminó sus datos',
  'platform.contact.reviewed': 'Mensaje del sitio revisado',
  'platform.contact.exported': 'Datos de contacto exportados',
  'platform.contact.erased': 'Datos de contacto eliminados',
  'platform.administrator.designated': 'Administrador designado',
  'platform.administrator.revoked': 'Administrador retirado',
  'tenant.provisioned': 'Espacio de trabajo creado',
  'tenant.suspended': 'Espacio de trabajo suspendido',
  'tenant.active': 'Espacio de trabajo activado',
  'tenant.purged': 'Datos de la empresa destruidos'
};

/** The record of who did what, newest first. */
@Component({
  selector: 'kronflow-record-list',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, StateViewComponent],
  template: `
    <kronflow-state-view [state]="state()" (retry)="more()" />
    @if (items().length) {
      <ul>
        @for (item of items(); track item.id) {
          <li>
            <strong>{{ label(item.event) }}</strong>
            <span class="muted">
              <time [attr.datetime]="item.created_at">{{ item.created_at | date: 'dd-MM-yyyy HH:mm' }}</time>
              @if (item.actor) { · {{ item.actor }} }
              @if (showCompany() && item.company_id) { · empresa {{ item.company_id }} }
            </span>
          </li>
        }
      </ul>
      @if (hasMore()) {
        <button class="btn btn-secondary btn-sm" type="button" [disabled]="state() === 'loading'" (click)="more()">Ver anteriores</button>
      }
    }
  `,
  styles: `
    ul { list-style: none; margin: 0 0 16px; padding: 0; }
    li { display: grid; gap: 2px; padding: 12px 0; border-bottom: 1px solid var(--kf-border); overflow-wrap: anywhere; }
  `
})
export class RecordListComponent implements OnInit {
  readonly load = input.required<(before?: number) => Observable<Page<RecordedEvent>>>();
  readonly showCompany = input(false);
  readonly items = signal<RecordedEvent[]>([]);
  readonly hasMore = signal(false);
  readonly state = signal<ViewState>('loading');

  ngOnInit(): void {
    this.more();
  }

  more(): void {
    this.state.set('loading');
    this.load()(this.items().at(-1)?.id).subscribe({
      next: (page) => {
        this.items.update((items) => [...items, ...page.items]);
        this.hasMore.set(page.more);
        this.state.set(this.items().length ? 'ready' : 'empty');
      },
      error: (error) => {
        const kind = classifyHttpError(error);
        this.state.set(kind === 'offline' || kind === 'forbidden' ? kind : 'error');
      }
    });
  }

  label(event: string): string {
    return LABELS[event] ?? event;
  }
}
