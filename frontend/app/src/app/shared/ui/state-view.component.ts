import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { LucideCircleAlert, LucideInbox, LucideLock, LucideRefreshCw, LucideWifiOff } from '@lucide/angular';

/** Functional states every data view can be in. `ready` renders nothing. */
export type ViewState = 'loading' | 'empty' | 'error' | 'forbidden' | 'offline' | 'ready';

const defaults: Record<Exclude<ViewState, 'ready'>, { title: string; description: string }> = {
  loading: { title: 'Cargando…', description: '' },
  empty: { title: 'Todavía no hay datos', description: 'Cuando existan registros aparecerán aquí.' },
  error: { title: 'No pudimos cargar esta sección', description: 'El servicio no respondió. Reintenta en unos segundos.' },
  forbidden: { title: 'No tienes acceso a esta sección', description: 'Tu rol no incluye este permiso. Pide acceso a quien administra tu empresa.' },
  offline: { title: 'Sin conexión', description: 'Revisa tu conexión a internet. Reintentaremos cuando vuelvas a estar en línea.' }
};

/**
 * Molecule that renders the non-ready states of a view with one consistent pattern:
 * icon + title + description + optional retry and projected actions. Loading uses a skeleton
 * list with aria-busy so the layout does not jump.
 */
@Component({
  selector: 'kronflow-state-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [LucideInbox, LucideCircleAlert, LucideLock, LucideWifiOff, LucideRefreshCw],
  template: `
    @switch (state()) {
      @case ('ready') {}
      @case ('loading') {
        <div class="state-loading" role="status" aria-busy="true" [attr.aria-label]="resolvedTitle()">
          @for (row of rows(); track $index) {
            <span class="skeleton-block" [style.width]="row"></span>
          }
        </div>
      }
      @default {
        <section class="state" [class.compact]="compact()" [attr.role]="isProblem() ? 'alert' : 'status'">
          <span class="state-icon" aria-hidden="true">
            @switch (state()) {
              @case ('error') { <svg lucideCircleAlert size="20"></svg> }
              @case ('forbidden') { <svg lucideLock size="20"></svg> }
              @case ('offline') { <svg lucideWifiOff size="20"></svg> }
              @default { <svg lucideInbox size="20"></svg> }
            }
          </span>
          <h2 class="state-title">{{ resolvedTitle() }}</h2>
          @if (resolvedDescription()) {
            <p class="state-description">{{ resolvedDescription() }}</p>
          }
          <div class="state-actions">
            @if (retryable()) {
              <button type="button" class="btn btn-secondary btn-sm" (click)="retry.emit()">
                <svg lucideRefreshCw size="14" aria-hidden="true"></svg>
                Reintentar
              </button>
            }
            <ng-content />
          </div>
        </section>
      }
    }
  `,
  styles: `
    :host {
      display: block;
    }

    .state {
      display: grid;
      justify-items: center;
      gap: var(--kf-space-2);
      padding: var(--kf-space-12) var(--kf-space-6);
      text-align: center;
      border: 1px dashed var(--kf-border-strong);
      border-radius: var(--kf-card-radius);
    }

    .state.compact {
      padding: var(--kf-space-8) var(--kf-space-4);
    }

    .state-icon {
      display: grid;
      place-items: center;
      width: 40px;
      height: 40px;
      border-radius: var(--kf-radius-8);
      border: 1px solid var(--kf-border);
      background: var(--kf-surface);
      color: var(--kf-text-secondary);
      margin-bottom: var(--kf-space-1);
    }

    .state-title {
      margin: 0;
      font-size: var(--kf-font-size-16);
      font-weight: var(--kf-font-weight-semibold);
    }

    .state-description {
      margin: 0;
      max-width: 52ch;
      color: var(--kf-text-secondary);
      font-size: var(--kf-font-size-14);
    }

    .state-actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: var(--kf-space-2);
      margin-top: var(--kf-space-2);
    }

    .state-actions:empty {
      display: none;
    }

    .state-loading {
      display: grid;
      gap: var(--kf-space-3);
      padding: var(--kf-space-4) 0;
    }

    .state-loading .skeleton-block {
      height: 14px;
    }
  `
})
export class StateViewComponent {
  readonly state = input.required<ViewState>();
  readonly title = input('');
  readonly description = input('');
  readonly compact = input(false);
  /** Shows a Reintentar button for error and offline states. */
  readonly canRetry = input(true);
  readonly retry = output<void>();

  readonly isProblem = computed(() => this.state() === 'error' || this.state() === 'offline');
  readonly retryable = computed(() => this.canRetry() && this.isProblem());
  readonly rows = computed(() => ['100%', '92%', '96%', '70%']);
  readonly resolvedTitle = computed(() => {
    const state = this.state();
    return this.title() || (state === 'ready' ? '' : defaults[state].title);
  });
  readonly resolvedDescription = computed(() => {
    const state = this.state();
    return this.description() || (state === 'ready' ? '' : defaults[state].description);
  });
}
