import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AuthError } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AuthLayoutComponent } from '@layouts/auth-layout/auth-layout.component';

@Component({
  selector: 'kronflow-reset-password',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, RouterLink, AuthLayoutComponent],
  templateUrl: './reset-password-page.component.html',
  styleUrl: './reset-password-page.component.css'
})
export class ResetPasswordComponent {
  private readonly fb = inject(FormBuilder);
  private readonly router = inject(Router);
  private readonly auth = inject(AuthService);

  readonly isSubmitting = signal(false);
  readonly errorMessage = signal('');
  readonly successMessage = signal('');

  // The email comes from the forgot-password step through navigation state, never the URL.
  private readonly initialEmail = this.readNavigationEmail();

  readonly form = this.fb.nonNullable.group({
    email: [this.initialEmail, [Validators.required, Validators.email, Validators.maxLength(254)]],
    token: ['', [Validators.required, Validators.pattern(/^\s*\d{3}[\s-]?\d{3}\s*$/)]],
    password: ['', Validators.required],
    confirmPassword: ['', Validators.required]
  });

  reset(): void {
    const { email, token, password, confirmPassword } = this.form.getRawValue();
    if (this.form.invalid || password !== confirmPassword) {
      this.form.markAllAsTouched();
      if (password !== confirmPassword) {
        this.errorMessage.set('Las contrasenas no coinciden.');
      }
      return;
    }

    this.isSubmitting.set(true);
    this.errorMessage.set('');
    this.successMessage.set('');
    this.auth.resetPassword(email.trim(), this.normalizeToken(token), password).subscribe({
      next: () => {
        this.successMessage.set('Contrasena actualizada. Ya puedes iniciar sesion.');
        setTimeout(() => void this.router.navigate(['/login']), 900);
      },
      error: (error: AuthError) => {
        this.errorMessage.set(error.message || 'No pudimos cambiar la contrasena.');
        this.isSubmitting.set(false);
      },
      complete: () => this.isSubmitting.set(false)
    });
  }

  private readNavigationEmail(): string {
    const state = this.router.getCurrentNavigation()?.extras.state ?? history.state;
    const email = (state as { email?: unknown } | null)?.email;
    return typeof email === 'string' ? email : '';
  }

  private normalizeToken(token: string): string {
    const digits = token.replace(/\D/g, '');
    if (digits.length !== 6) {
      return token.trim();
    }
    return `${digits.slice(0, 3)}-${digits.slice(3)}`;
  }
}
