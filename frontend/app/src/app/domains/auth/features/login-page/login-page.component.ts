import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { environment } from '@env/environment';
import { AuthLayoutComponent } from '@layouts/auth-layout/auth-layout.component';

const IDENTITY_MESSAGES: Readonly<Record<string, string>> = {
  expired: 'Tu sesión terminó o el ingreso caducó. Vuelve a ingresar.',
  cancelled: 'Cancelaste el ingreso con KronIAM.',
  denied: 'Tu cuenta no tiene acceso a KronFlow en este momento. Contacta a tu administrador.',
  limited: 'Demasiados intentos de ingreso. Espera un minuto y vuelve a intentar.',
  unavailable: 'El ingreso no está disponible en este momento. Intenta nuevamente en unos minutos.',
  failed: 'No pudimos validar el ingreso con KronIAM. Intenta nuevamente.'
};

/** KronIAM asks for the credentials. KronFlow never sees them. */
@Component({
  selector: 'kronflow-login',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AuthLayoutComponent],
  template: `
    <kronflow-auth-layout>
      <section class="login">
        <a class="back" [href]="landingUrl">Volver a KronFlow</a>
        <h1>Iniciar sesión</h1>
        <p class="muted">Ingresas con tu cuenta de KronIAM, el servicio de identidad de Blandskron. Allí también cambias tu contraseña o la recuperas.</p>
        @if (message()) {
          <p class="error" role="alert">{{ message() }}</p>
        }
        <button class="btn btn-primary" type="button" (click)="auth.signIn(return_to())">Continuar con KronIAM</button>
        <button class="btn btn-secondary" type="button" (click)="auth.signIn(return_to(), 'create')">Crear cuenta</button>
      </section>
    </kronflow-auth-layout>
  `,
  styles: `
    .login { display: grid; gap: 12px; }
    h1, p { margin: 0; }
    .back { justify-self: start; color: var(--kf-text); text-decoration: underline; text-underline-offset: 3px; font-weight: var(--kf-font-weight-medium); }
    .error { color: var(--error-text); }
  `
})
export class LoginComponent {
  readonly auth = inject(AuthService);
  readonly landingUrl = environment.landingUrl;
  readonly return_to = input<string>();
  /** Outcome of the sign-in. Only known values are shown. */
  readonly identity = input<string>();
  readonly message = computed(() => {
    const outcome = this.identity() ?? '';
    return Object.hasOwn(IDENTITY_MESSAGES, outcome) ? IDENTITY_MESSAGES[outcome] : '';
  });
}
