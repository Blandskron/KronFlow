import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';

export interface TabItem {
  id: string;
  label: string;
  badge?: string | number;
}

@Component({
  selector: 'kronflow-tabs',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="kf-tabs" role="tablist" [attr.aria-label]="ariaLabel()">
      @for (tab of tabs(); track tab.id; let idx = $index) {
        <button
          type="button"
          role="tab"
          class="kf-tab"
          [class.active]="activeId() === tab.id"
          [attr.aria-selected]="activeId() === tab.id"
          [attr.tabindex]="activeId() === tab.id ? 0 : -1"
          (click)="selected.emit(tab.id)"
          (keydown)="onKeydown($event, idx)"
        >
          <span>{{ tab.label }}</span>
          @if (tab.badge !== undefined && tab.badge !== '') {
            <span class="badge badge-neutral">{{ tab.badge }}</span>
          }
        </button>
      }
    </div>
  `,
  styles: `
    .kf-tabs {
      display: flex;
      gap: var(--kf-space-1);
      border-bottom: 1px solid var(--kf-border);
      overflow-x: auto;
      scrollbar-width: none;
    }

    .kf-tab {
      position: relative;
      display: inline-flex;
      align-items: center;
      gap: var(--kf-space-2);
      min-height: 40px;
      padding: 0 var(--kf-space-3);
      border: 0;
      background: transparent;
      color: var(--kf-text-secondary);
      font-size: var(--kf-font-size-14);
      font-weight: var(--kf-font-weight-medium);
      white-space: nowrap;
      transition: color var(--kf-duration-150) var(--kf-ease-out);
    }

    .kf-tab:hover {
      color: var(--kf-text);
    }

    .kf-tab.active {
      color: var(--kf-text);
    }

    .kf-tab.active::after {
      content: '';
      position: absolute;
      left: var(--kf-space-2);
      right: var(--kf-space-2);
      bottom: -1px;
      height: 2px;
      border-radius: 2px 2px 0 0;
      background: var(--kf-text);
    }
  `
})
export class TabsComponent {
  readonly tabs = input.required<readonly TabItem[]>();
  readonly activeId = input.required<string>();
  readonly ariaLabel = input<string>('Secciones');
  readonly selected = output<string>();

  onKeydown(event: KeyboardEvent, index: number): void {
    const items = this.tabs();
    if (!items.length) {
      return;
    }

    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight') {
      nextIndex = (index + 1) % items.length;
    } else if (event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + items.length) % items.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = items.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      this.selected.emit(items[nextIndex].id);
    }
  }
}
