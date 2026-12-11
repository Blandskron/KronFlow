import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

export type AlertTone = 'info' | 'success' | 'warning' | 'danger';

@Component({
  selector: 'kronflow-alert',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div [class]="alertClass()" [attr.role]="role()">
      <div class="alert-body">
        @if (title()) {
          <strong>{{ title() }}</strong>
        }
        <div class="alert-message"><ng-content /></div>
      </div>
      @if (dismissible()) {
        <button
          type="button"
          class="alert-close"
          aria-label="Cerrar mensaje"
          (click)="dismissed.emit()"
        >
          ×
        </button>
      }
    </div>
  `,
  styles: `
    .kf-alert {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: var(--space-3);
      padding: var(--space-3) var(--space-4);
      border-radius: var(--radius-md);
      border: 1px solid transparent;
      font-size: var(--text-sm);
      line-height: 1.5;
    }

    .alert-body {
      display: grid;
      gap: var(--space-1);
    }

    .kf-alert-info {
      background: var(--kf-bg-subtle);
      color: var(--kf-text);
      border-color: var(--kf-border);
      border-left: 3px solid var(--kf-info);
    }

    .kf-alert-info strong {
      color: var(--kf-info);
    }

    .kf-alert-success {
      background: var(--kf-bg-subtle);
      color: var(--kf-text);
      border-color: var(--kf-border);
      border-left: 3px solid var(--kf-success);
    }

    .kf-alert-success strong {
      color: var(--kf-success);
    }

    .kf-alert-warning {
      background: var(--kf-bg-subtle);
      color: var(--kf-text);
      border-color: var(--kf-border);
      border-left: 3px solid var(--kf-warning);
    }

    .kf-alert-warning strong {
      color: var(--kf-warning);
    }

    .kf-alert-danger {
      background: var(--kf-bg-subtle);
      color: var(--kf-text);
      border-color: var(--kf-border);
      border-left: 3px solid var(--kf-danger);
    }

    .kf-alert-danger strong {
      color: var(--kf-danger);
    }

    .alert-close {
      border: 0;
      background: transparent;
      color: inherit;
      font-size: 1.25rem;
      line-height: 1;
      padding: 2px 6px;
      border-radius: var(--radius-sm);
    }
  `
})
export class AlertComponent {
  readonly tone = input<AlertTone>('info');
  readonly title = input<string>('');
  readonly dismissible = input<boolean>(false);
  readonly dismissed = output<void>();

  readonly alertClass = computed(() => `kf-alert kf-alert-${this.tone()}`);
  readonly role = computed(() => (this.tone() === 'danger' || this.tone() === 'warning' ? 'alert' : 'status'));
}
