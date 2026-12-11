import { ChangeDetectionStrategy, Component, input } from '@angular/core';

@Component({
  selector: 'kronflow-skeleton',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="kf-skeleton" [style.height]="height()" [style.width]="width()" aria-hidden="true"></div>
  `,
  styles: `
    .kf-skeleton {
      border-radius: var(--kf-radius-8);
      background: var(--kf-bg-muted);
      animation: kf-pulse 1.4s var(--kf-ease-in-out) infinite;
    }
  `
})
export class SkeletonComponent {
  readonly width = input<string>('100%');
  readonly height = input<string>('72px');
}
