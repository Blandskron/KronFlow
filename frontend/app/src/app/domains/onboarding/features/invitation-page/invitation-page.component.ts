import { DatePipe, DOCUMENT } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Observable, finalize } from 'rxjs';
import { AuthError, InvitationPreview } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AuthLayoutComponent } from '@layouts/auth-layout/auth-layout.component';

/** Only this tab has it, and only until the invitation is answered. */
const TOKEN_KEY = 'kronflow.invitation';
const ROLES: Readonly<Record<string, string>> = {
  TENANT_OWNER: 'Propietario',
  TENANT_ADMIN: 'Administrador',
  MANAGER: 'Manager',
  VENDEDOR: 'Vendedor',
  AGENT_SUPERVISOR: 'Supervisor',
  AGENT_OPERATOR: 'Operador',
  VIEWER: 'Lector'
};

/** The link of an invitation. Its token comes after `#`, so no server ever receives it in an address. */
@Component({
  selector: 'kronflow-invitation-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AuthLayoutComponent, DatePipe, RouterLink],
  template: `
    <kronflow-auth-layout>
      <section class="invitation" [attr.aria-busy]="busy()">
        @if (outcome(); as message) {
          <h1>{{ message.title }}</h1>
          <p class="muted" role="status">{{ message.text }}</p>
          <a class="btn btn-secondary" routerLink="/login">Ir a KronFlow</a>
        } @else if (!auth.session()) {
          <h1>Te invitaron a KronFlow</h1>
          <p class="muted">Ingresa con tu cuenta de KronIAM o crea una con el correo donde recibiste la invitación. Después volverás aquí.</p>
          <button class="btn btn-primary" type="button" (click)="auth.signIn('/invitation')">Continuar con KronIAM</button>
          <button class="btn btn-secondary" type="button" (click)="auth.signIn('/invitation', 'create')">Crear cuenta</button>
        } @else if (invitation(); as found) {
          <h1>Te invitaron a {{ found.company }}</h1>
          <p class="muted">
            Rol: {{ role(found.role_code) }}. La invitación es para {{ found.email }} y vence el {{ found.expires_at | date: 'dd-MM-yyyy HH:mm' }}.
          </p>
          @switch (found.standing) {
            @case ('mismatch') {
              <p>Ingresaste como {{ auth.currentUser()?.email }}. Cierra la sesión y entra con la cuenta que usa el correo de la invitación.</p>
            }
            @case ('taken') {
              <p>Otra persona ya pidió entrar con este enlace. Pide uno nuevo a quien administra la empresa.</p>
            }
            @case ('waiting') {
              <p role="status">Ya pediste entrar. Cuando alguien del equipo lo apruebe, la empresa aparecerá en tu cuenta.</p>
            }
            @case ('request') {
              <p>Tu correo {{ auth.currentUser()?.email }} no está verificado en KronIAM. Puedes pedir entrar y alguien del equipo lo aprobará.</p>
            }
          }
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          @if (found.standing === 'accept' || found.standing === 'request') {
            <button class="btn btn-primary" type="button" [disabled]="busy()" (click)="accept()">
              {{ found.standing === 'accept' ? 'Aceptar y entrar' : 'Pedir entrar' }}
            </button>
          }
          @if (found.standing === 'accept' || found.standing === 'waiting') {
            <button class="btn btn-secondary" type="button" [disabled]="busy()" (click)="reject()">Rechazar invitación</button>
          }
          <button class="btn btn-secondary" type="button" [disabled]="busy()" (click)="logout()">Usar otra cuenta</button>
        } @else {
          <h1>Te invitaron a KronFlow</h1>
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
            <button class="btn btn-primary" type="button" (click)="load()">Reintentar</button>
          } @else {
            <p class="muted" role="status">Revisando la invitación…</p>
          }
        }
      </section>
    </kronflow-auth-layout>
  `,
  styles: `
    .invitation { display: grid; gap: 12px; }
    h1, p { margin: 0; }
    .error { color: var(--error-text); }
  `
})
export class InvitationPageComponent {
  readonly auth = inject(AuthService);
  private readonly document = inject(DOCUMENT);
  private readonly token = this.takeToken();

  readonly invitation = signal<InvitationPreview | null>(null);
  readonly outcome = signal<{ title: string; text: string } | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');

  constructor() {
    if (!this.token) {
      this.finish('Este enlace no sirve', 'Ábrelo completo desde el correo o pide otra invitación a quien administra la empresa.');
    } else if (this.auth.session()) {
      this.load();
    }
  }

  role(code: string): string {
    return ROLES[code] ?? code;
  }

  load(): void {
    this.run(this.auth.previewInvitation(this.token), (found) => this.invitation.set(found));
  }

  accept(): void {
    this.run(this.auth.acceptInvitation(this.token), () => this.invitation.update((found) => found && { ...found, standing: 'waiting' }));
  }

  reject(): void {
    this.run(this.auth.rejectInvitation(this.token), () => this.finish('Invitación rechazada', 'Si cambias de idea, pide otra a quien administra la empresa.'));
  }

  logout(): void {
    this.run(this.auth.logout(), () => this.auth.goToLogin());
  }

  private run<T>(request: Observable<T>, done: (value: T) => void): void {
    this.busy.set(true);
    this.error.set('');
    request.pipe(finalize(() => this.busy.set(false))).subscribe({
      next: done,
      error: ({ code, message }: AuthError) => {
        if (code === 'INVITATION_INVALID' || code === 'INVITATION_EXPIRED') {
          this.finish('Esta invitación ya no sirve', message);
        } else {
          this.error.set(message);
        }
      }
    });
  }

  private finish(title: string, text: string): void {
    this.storage((session) => session.removeItem(TOKEN_KEY));
    this.outcome.set({ title, text });
  }

  /** Out of the address at once: it must not stay in the history nor in a screenshot. */
  private takeToken(): string {
    const { hash, pathname } = this.document.location;
    const token = /^#token=([\w-]{20,128})$/.exec(hash)?.[1];
    if (hash) {
      this.document.defaultView?.history.replaceState(null, '', pathname);
    }
    if (token) {
      this.storage((session) => session.setItem(TOKEN_KEY, token));
      return token;
    }
    return this.storage((session) => session.getItem(TOKEN_KEY)) ?? '';
  }

  private storage<T>(use: (session: Storage) => T): T | null {
    try {
      return use(sessionStorage);
    } catch {
      return null; // Blocked by the browser: the link still works while the page is open.
    }
  }
}
