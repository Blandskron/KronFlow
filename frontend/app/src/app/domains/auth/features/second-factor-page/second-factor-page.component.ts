import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { finalize } from 'rxjs';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AuthLayoutComponent } from '@layouts/auth-layout/auth-layout.component';

/** KronIAM keeps the second factor. This page only says why it is needed and signs the person in again. */
@Component({
  selector: 'kronflow-second-factor-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AuthLayoutComponent, RouterLink],
  template: `
    <kronflow-auth-layout>
      <section class="second-factor">
        @if (hasIt()) {
          <h1>Confirma que eres tú</h1>
          <p class="muted">Esta acción es delicada. Vuelve a identificarte en KronIAM y repítela en los 15 minutos siguientes.</p>
        } @else {
          <h1>Protege tu cuenta con un segundo factor</h1>
          <p class="muted">
            {{ required()
              ? 'Quien administra una empresa necesita un segundo factor para entrar a KronFlow.'
              : 'Esta acción es delicada y necesita un segundo factor.' }}
            Configúralo en KronIAM con una aplicación de códigos o una passkey y después continúa aquí.
          </p>
          <a class="btn btn-secondary" [href]="auth.externalSession()?.second_factor_url" target="_blank" rel="noopener">
            Configurar en KronIAM (se abre en otra pestaña)
          </a>
        }
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        <button class="btn btn-primary" type="button" (click)="auth.startExternalLogin(return_to() ?? '', true)">
          {{ hasIt() ? 'Identificarme de nuevo' : 'Ya lo configuré, continuar' }}
        </button>
        @if (required()) {
          <button class="btn btn-secondary" type="button" [disabled]="leaving()" (click)="logout()">Cerrar sesión</button>
        } @else {
          <a class="btn btn-secondary" routerLink="/app/home">Volver al inicio</a>
        }
      </section>
    </kronflow-auth-layout>
  `,
  styles: `
    .second-factor { display: grid; gap: 12px; }
    h1, p { margin: 0; }
    .error { color: var(--error-text); }
  `
})
export class SecondFactorPageComponent {
  readonly auth = inject(AuthService);
  readonly return_to = input<string>();
  readonly required = this.auth.requiresSecondFactor;
  readonly hasIt = computed(() => this.auth.currentUser()?.profile.mfa_enabled ?? false);
  readonly leaving = signal(false);
  readonly error = signal('');

  logout(): void {
    this.leaving.set(true);
    this.error.set('');
    this.auth
      .logout()
      .pipe(finalize(() => this.leaving.set(false)))
      .subscribe({
        next: () => this.auth.goToLogin(),
        error: () => this.error.set('No pudimos cerrar la sesión. Intenta nuevamente.')
      });
  }
}
