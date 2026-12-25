import { DOCUMENT } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal, viewChild } from '@angular/core';
import { finalize } from 'rxjs';
import { downloadJson } from '@core/utils/download';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { AuthError } from '@domains/auth/domain/auth.model';
import { DialogComponent } from '@shared/ui';

/** Rights over the own data. Also for who belongs to no company. */
@Component({
  selector: 'kronflow-account-data',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DialogComponent],
  template: `
    <section class="account-data" aria-labelledby="account-data-title">
      <h3 id="account-data-title">Tus datos en KronFlow</h3>
      <p class="muted">Descarga una copia o elimínalos. Tu cuenta de KronIAM y los registros de tus empresas no cambian.</p>
      @if (message()) {
        <p role="status">{{ message() }}</p>
      }
      @if (error() && !asking()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      <div class="actions">
        <button class="btn btn-secondary" type="button" [disabled]="busy()" (click)="download()">Descargar mis datos</button>
        <button class="btn btn-secondary" type="button" [disabled]="busy()" (click)="ask()">Eliminar mis datos</button>
      </div>
    </section>
    <kronflow-dialog title="Eliminar tus datos de KronFlow" titleId="erase-title" (closed)="asking.set(false)">
      <p>Sales de todas tus empresas y se eliminan tu perfil, tu foto y los mensajes que enviaste desde el sitio público. No se puede deshacer.</p>
      <p>Para cerrar además tu cuenta, hazlo en KronIAM.</p>
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      <button class="btn btn-danger" type="button" [disabled]="busy()" (click)="erase()">
        {{ busy() ? 'Eliminando…' : 'Eliminar definitivamente' }}
      </button>
    </kronflow-dialog>
  `,
  styles: `
    .account-data { display: grid; gap: 12px; margin-top: 24px; }
    h3, .account-data p { margin: 0; }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; }
    .error { color: var(--error-text); }
  `
})
export class AccountDataComponent {
  private readonly auth = inject(AuthService);
  private readonly document = inject(DOCUMENT);
  private readonly dialog = viewChild.required(DialogComponent);
  readonly asking = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly message = signal('');

  download(): void {
    this.start();
    this.auth.exportMyData().pipe(finalize(() => this.busy.set(false))).subscribe({
      next: (data) => {
        downloadJson(this.document, data, 'kronflow-mis-datos.json');
        this.message.set('Tu copia se descargó.');
      },
      error: (error: AuthError) => this.error.set(error.message)
    });
  }

  ask(): void {
    this.error.set('');
    this.asking.set(true);
    this.dialog().open();
  }

  erase(): void {
    this.start();
    this.auth.eraseMyData().pipe(finalize(() => this.busy.set(false))).subscribe({
      next: () => this.auth.goToLogin(),
      error: (error: AuthError) => this.error.set(error.message)
    });
  }

  private start(): void {
    this.busy.set(true);
    this.error.set('');
    this.message.set('');
  }
}
