import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

export type StatTone = 'default' | 'primary' | 'success' | 'warning' | 'danger';

@Component({
  selector: 'kronflow-stat-card',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <article [class]="cardClass()">
      <span class="stat-label">{{ label() }}</span>
      <strong class="stat-value">{{ value() }}</strong>
      @if (hint()) {
        <small class="stat-hint">{{ hint() }}</small>
      }
    </article>
  `,
  styles: `
    .stat-card {
      display: grid;
      gap: var(--kf-space-1);
      padding: var(--kf-space-4) var(--kf-space-5);
    }

    .stat-label {
      font-size: var(--kf-font-size-13);
      color: var(--kf-text-secondary);
    }

    .stat-value {
      font-variant-numeric: tabular-nums;
      font-size: var(--kf-font-size-24);
      font-weight: var(--kf-font-weight-semibold);
      line-height: 1.2;
      letter-spacing: -0.02em;
    }

    .stat-hint {
      font-size: var(--kf-font-size-12);
      color: var(--kf-text-tertiary);
    }

    .stat-tone-primary {
      border-top: 2px solid var(--kf-accent);
    }

    .stat-tone-success .stat-value {
      color: var(--kf-success);
    }

    .stat-tone-warning .stat-value {
      color: var(--kf-warning);
    }

    .stat-tone-danger .stat-value {
      color: var(--kf-danger);
    }
  `
})
export class StatCardComponent {
  readonly label = input.required<string>();
  readonly value = input.required<string | number>();
  readonly hint = input<string>('');
  readonly tone = input<StatTone>('default');

  readonly cardClass = computed(() => `card stat-card stat-tone-${this.tone()}`);
}
