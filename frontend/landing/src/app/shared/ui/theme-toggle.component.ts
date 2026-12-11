// GENERATED from frontend/design-system — edit the source and run `npm run ds:sync`.
import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { LucideMoon, LucideSun } from '@lucide/angular';
import { ThemeService } from '@core/services/theme.service';

@Component({
  selector: 'kronflow-theme-toggle',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [LucideMoon, LucideSun],
  template: `
    <button class="icon-btn" type="button" [attr.aria-label]="label()" [title]="label()" (click)="theme.toggle()">
      @if (theme.isDark()) {
        <svg lucideSun size="18" aria-hidden="true"></svg>
      } @else {
        <svg lucideMoon size="18" aria-hidden="true"></svg>
      }
    </button>
  `
})
export class ThemeToggleComponent {
  readonly theme = inject(ThemeService);
  readonly label = computed(() => (this.theme.isDark() ? 'Activar modo claro' : 'Activar modo oscuro'));
}
