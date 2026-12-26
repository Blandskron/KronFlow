import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  LucideBarChart3,
  LucideBell,
  LucideBookOpen,
  LucideBot,
  LucideHome,
  LucideKanban,
  LucideLogOut,
  LucideMegaphone,
  LucideMenu,
  LucideMessageSquare,
  LucidePlug,
  LucideSettings,
  LucideShieldCheck,
  LucideSmartphone,
  LucideSparkles,
  LucideTarget,
  LucideUsers,
  LucideWifiOff,
  LucideWorkflow,
  LucideX
} from '@lucide/angular';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';
import { AuthError } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { ToastService } from '@core/services/toast.service';
import { NetworkStatusService } from '@core/services/network-status.service';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { ThemeToggleComponent, ToastContainerComponent } from '@shared/ui';

interface NavItem {
  path: string;
  label: string;
  icon: string;
}

/** CRM application frame: grouped sidebar, slim top bar, mobile drawer and offline banner. */
@Component({
  selector: 'kronflow-app-shell',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    RouterOutlet,
    RouterLink,
    RouterLinkActive,
    ThemeToggleComponent,
    ToastContainerComponent,
    LucideHome,
    LucideSmartphone,
    LucideMessageSquare,
    LucideWorkflow,
    LucideBarChart3,
    LucideBell,
    LucideUsers,
    LucideLogOut,
    LucideBookOpen,
    LucideBot,
    LucideMegaphone,
    LucidePlug,
    LucideSparkles,
    LucideSettings,
    LucideShieldCheck,
  LucideShieldCheck,
    LucideMenu,
    LucideX,
    LucideTarget,
    LucideKanban,
    LucideWifiOff
  ],
  templateUrl: './app-shell.component.html',
  styleUrl: './app-shell.component.css',
  host: { '(document:keydown.escape)': 'closeNav()' }
})
export class AppShellComponent {
  private readonly router = inject(Router);
  private readonly workspace = inject(WorkspaceStateService);
  private readonly auth = inject(AuthService);
  readonly online = inject(NetworkStatusService).online;

  readonly navOpen = signal(false);
  readonly notificationCount = computed(() => 0);
  private readonly toast = inject(ToastService);
  readonly tenants = computed(() => this.auth.session()?.tenants ?? []);
  readonly tenantId = computed(() => this.auth.currentTenantId());
  readonly isAdministrator = this.auth.isAdministrator;
  readonly avatar = computed(() => this.auth.currentUser()?.profile.avatar_url ?? '');
  readonly tenantLogo = computed(() => this.auth.currentTenant()?.logo_url || '');
  readonly brandName = computed(() => this.auth.currentTenant()?.name || 'KronFlow');
  readonly displayName = computed(() => this.auth.displayName() || 'Tu cuenta');
  readonly email = computed(() => this.auth.currentUser()?.email ?? '');
  readonly initials = computed(() =>
    this.displayName()
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part.charAt(0).toUpperCase())
      .join('') || 'K'
  );

  readonly navGroups: { id: string; label: string; items: NavItem[] }[] = [
    {
      id: 'operate',
      label: 'Operación',
      items: [
        { path: '/app/home', label: 'Inicio', icon: 'home' },
        { path: '/app/conversations', label: 'Bandeja', icon: 'inbox' },
        { path: '/app/contacts', label: 'Contactos', icon: 'users' },
        { path: '/app/leads', label: 'Leads', icon: 'target' },
        { path: '/app/opportunities', label: 'Pipeline', icon: 'pipeline' }
      ]
    },
    {
      id: 'ai',
      label: 'Inteligencia',
      items: [
        { path: '/app/business-context', label: 'Contexto', icon: 'book' },
        { path: '/app/agents', label: 'Agentes', icon: 'bot' },
        { path: '/app/ai-proposals', label: 'Propuestas IA', icon: 'sparkles' },
        { path: '/app/workflows', label: 'Automatizaciones', icon: 'workflow' }
      ]
    },
    {
      id: 'channels',
      label: 'Canales y crecimiento',
      items: [
        { path: '/app/whatsapp', label: 'WhatsApp', icon: 'smartphone' },
        { path: '/app/tools', label: 'Integraciones', icon: 'plug' },
        { path: '/app/campaigns', label: 'Campañas', icon: 'megaphone' },
        { path: '/app/analytics', label: 'Métricas', icon: 'chart' }
      ]
    }
  ];

  constructor() {
    this.router.events
      .pipe(filter((event) => event instanceof NavigationEnd), takeUntilDestroyed())
      .subscribe(() => this.navOpen.set(false));
  }

  closeNav(): void {
    this.navOpen.set(false);
  }

  logout(): void {
    this.auth.logout().subscribe({
      next: () => {
        this.workspace.logout();
        void this.router.navigate(['/login']);
      },
      error: (error: AuthError) => this.toast.error(error.message)
    });
  }

  selectTenant(event: Event): void {
    const select = event.target as HTMLSelectElement;
    this.auth.selectTenant(Number(select.value)).subscribe({
      error: (error: AuthError) => {
        select.value = String(this.tenantId());
        this.toast.error(error.message);
      }
    });
  }
}
