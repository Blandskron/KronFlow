import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { LucideArrowRight, LucidePlus, LucideSearch, LucideSettings } from '@lucide/angular';
import {
  AlertComponent,
  BadgeComponent,
  EmptyStateComponent,
  PageHeaderComponent,
  StatCardComponent,
  StateViewComponent,
  TabsComponent,
  ThemeToggleComponent,
  ViewState
} from '@shared/ui';

interface Swatch {
  token: string;
  role: string;
}

/**
 * Living catalog of the KronFlow Design System (atoms → molecules → organisms) rendered with the
 * real tokens and Angular components. Public, lazy-loaded and excluded from search (noindex app).
 */
@Component({
  selector: 'kronflow-catalog-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    AlertComponent,
    BadgeComponent,
    EmptyStateComponent,
    PageHeaderComponent,
    StatCardComponent,
    StateViewComponent,
    TabsComponent,
    ThemeToggleComponent,
    LucidePlus,
    LucideSearch,
    LucideArrowRight,
    LucideSettings
  ],
  templateUrl: './catalog-page.component.html',
  styleUrl: './catalog-page.component.css'
})
export class CatalogPageComponent {
  readonly sections = [
    { id: 'foundations', label: 'Fundamentos' },
    { id: 'atoms', label: 'Átomos' },
    { id: 'molecules', label: 'Moléculas' },
    { id: 'organisms', label: 'Organismos' },
    { id: 'states', label: 'Estados' }
  ];

  readonly surfaces: Swatch[] = [
    { token: '--kf-bg', role: 'Fondo' },
    { token: '--kf-bg-subtle', role: 'Fondo secundario' },
    { token: '--kf-bg-muted', role: 'Fondo alternativo' },
    { token: '--kf-surface-raised', role: 'Superficie elevada' },
    { token: '--kf-border', role: 'Borde' },
    { token: '--kf-border-strong', role: 'Borde fuerte' }
  ];

  readonly inks: Swatch[] = [
    { token: '--kf-text', role: 'Texto principal' },
    { token: '--kf-text-secondary', role: 'Texto secundario' },
    { token: '--kf-text-tertiary', role: 'Texto terciario' },
    { token: '--kf-action', role: 'Acción principal' },
    { token: '--kf-accent', role: 'Acento de marca' },
    { token: '--kf-focus-ring', role: 'Foco' }
  ];

  readonly status: Swatch[] = [
    { token: '--kf-success', role: 'Éxito' },
    { token: '--kf-warning', role: 'Advertencia' },
    { token: '--kf-danger', role: 'Peligro' },
    { token: '--kf-info', role: 'Información' }
  ];

  readonly typeScale = [
    { token: '--kf-font-size-40', label: 'Display 40 / semibold' },
    { token: '--kf-font-size-32', label: 'Título 32' },
    { token: '--kf-font-size-24', label: 'Título 24' },
    { token: '--kf-font-size-18', label: 'Subtítulo 18' },
    { token: '--kf-font-size-16', label: 'Cuerpo 16' },
    { token: '--kf-font-size-14', label: 'Interfaz 14 (base de la app)' },
    { token: '--kf-font-size-12', label: 'Detalle 12' }
  ];

  readonly spacing = [4, 8, 12, 16, 24, 32, 48, 64];

  readonly tabs = [
    { id: 'open', label: 'Abiertas', badge: 12 },
    { id: 'mine', label: 'Asignadas a mí' },
    { id: 'closed', label: 'Cerradas' }
  ];
  readonly activeTab = signal('open');
  readonly segment = signal<'day' | 'week' | 'month'>('week');
  readonly states: ViewState[] = ['loading', 'empty', 'error', 'forbidden', 'offline'];

  readonly rows = [
    { name: 'Valentina Soto', stage: 'En proceso', tone: 'info' as const, channel: 'WhatsApp', score: 86 },
    { name: 'Martín Fuentes', stage: 'Contactado', tone: 'neutral' as const, channel: 'Webchat', score: 64 },
    { name: 'Tomás Araya', stage: 'Ganado', tone: 'success' as const, channel: 'WhatsApp', score: 42 }
  ];
}
