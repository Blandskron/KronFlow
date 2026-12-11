import { DatePipe } from '@angular/common';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { EMPTY, catchError, exhaustMap, finalize, map, timer } from 'rxjs';
import { API_BASE_URL } from '@core/config/api.config';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { ApiResponse } from '@shared/types/api.types';

type ConnectionStatus = 'disconnected' | 'connecting' | 'qr_pending' | 'connected' | 'pairing_required';
type ConnectionAction = 'connect' | 'scan' | 'wait' | 'retry' | 'relink' | 'none';

const causeLabels = {
  signed_out: 'Se cerró la sesión en WhatsApp.',
  invalid_session: 'Las credenciales del vínculo ya no son válidas.',
  replaced_session: 'WhatsApp reemplazó esta sesión por otra conexión.',
  provider_denied: 'WhatsApp rechazó la conexión.',
  device_mismatch: 'WhatsApp requiere vincular nuevamente el dispositivo.',
  temporary: 'La conexión con WhatsApp se interrumpió.',
  startup_failed: 'El conector no pudo iniciar la sesión.',
  workspace_unavailable: 'El espacio de trabajo todavía no está disponible para WhatsApp.',
  manual: 'La cuenta se desconectó desde KronFlow.'
};

interface WhatsAppSession {
  status: ConnectionStatus;
  qr?: string;
  diagnostics?: {
    status_changed_at: string;
    last_connected_at?: string;
    disconnect_cause?: keyof typeof causeLabels;
    recent_transitions?: { status: ConnectionStatus; changed_at: string }[];
    retry_attempts: number;
    retry_limit: number;
    next_retry_at?: string;
    retry_exhausted: boolean;
    next_action: ConnectionAction;
    qr_expires_at?: string;
  };
}

/**
 * Messages for the IAM error codes of `/tenants/{id}/whatsapp/`. IAM prefixes codes (`AUTH_409_…`), so
 * they are matched by suffix. `stopPolling` marks states a retry in a few seconds cannot fix.
 */
const errorMessages: { code: string; message: string; stopPolling?: boolean }[] = [
  {
    code: 'WHATSAPP_DISABLED',
    message: 'WhatsApp no está habilitado en esta instalación. Contacta a quien administra la plataforma.',
    stopPolling: true
  },
  {
    code: 'WORKSPACE_INACTIVE',
    message: 'Tu espacio de trabajo está inactivo. Reactívalo para vincular WhatsApp.',
    stopPolling: true
  },
  {
    code: 'WHATSAPP_WORKSPACE_NOT_READY',
    message: 'Tu espacio de trabajo todavía se está preparando para WhatsApp. Reintenta en unos minutos.'
  }
];

const statusLabels: Record<ConnectionStatus, string> = {
  disconnected: 'Sin conectar',
  connecting: 'Preparando la conexión…',
  qr_pending: 'Esperando el escaneo',
  connected: 'Conectado',
  pairing_required: 'Hay que volver a vincular la cuenta'
};

@Component({
  selector: 'kronflow-whatsapp-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, RouterLink],
  templateUrl: './whatsapp-page.component.html',
  styleUrl: './whatsapp-page.component.css'
})
export class WhatsAppPageComponent implements OnInit {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(AuthService);
  private readonly destroyRef = inject(DestroyRef);
  readonly session = signal<WhatsAppSession | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly confirmDisconnect = signal(false);
  /** Set when the connector cannot be used until an administrator acts; polling stops. */
  private readonly blocked = signal(false);
  private mutationVersion = 0;
  private qrExpiryTimer?: ReturnType<typeof setTimeout>;
  readonly statusLabels = statusLabels;
  readonly causeLabel = computed(() => {
    const cause = this.session()?.diagnostics?.disconnect_cause;
    return cause ? causeLabels[cause] : '';
  });
  readonly nextAction = computed<ConnectionAction>(() => {
    const state = this.session();
    if (!state) return 'none';
    if (state.status === 'qr_pending') return state.qr ? 'scan' : 'wait';
    return state.diagnostics?.next_action ?? (state.status === 'disconnected' ? 'connect' : 'none');
  });
  readonly statusLabel = computed(() => {
    const state = this.session();
    if (!state) return this.error() ? 'Estado no disponible' : 'Consultando conexión…';
    if (state.diagnostics?.retry_exhausted) return 'Se agotaron los intentos de reconexión';
    if (state.diagnostics?.next_retry_at) return 'Reconexión programada';
    if (state.status === 'qr_pending' && !state.qr) return 'Esperando un código nuevo';
    return statusLabels[state.status];
  });

  ngOnInit(): void {
    this.destroyRef.onDestroy(() => clearTimeout(this.qrExpiryTimer));
    timer(0, 2500).pipe(
      exhaustMap(() => {
        if (this.busy() || this.blocked()) return EMPTY;
        const version = this.mutationVersion;
        return this.request('GET').pipe(
          map((session) => ({ session, version })),
          catchError((error: unknown) => {
            if (version === this.mutationVersion) this.reportError(error, true);
            return EMPTY;
          })
        );
      }),
      takeUntilDestroyed(this.destroyRef)
    ).subscribe(({ session, version }) => {
      if (version !== this.mutationVersion) return;
      this.applySession(session);
      this.error.set('');
    });
  }

  update(method: 'POST' | 'DELETE'): void {
    if (this.busy()) return;
    this.mutationVersion++;
    this.busy.set(true);
    this.error.set('');
    this.request(method).pipe(
      finalize(() => this.busy.set(false)),
      takeUntilDestroyed(this.destroyRef)
    ).subscribe({
      next: (session) => {
        this.applySession(session);
        this.confirmDisconnect.set(false);
      },
      // A failed action keeps the last known state so its buttons stay available.
      error: (error: unknown) => this.reportError(error, false)
    });
  }

  private request(method: 'GET' | 'POST' | 'DELETE') {
    const url = `${API_BASE_URL}/tenants/${this.auth.getTenantId()}/whatsapp/`;
    return this.http.request<ApiResponse<WhatsAppSession>>(method, url).pipe(map((response) => response.data));
  }

  private reportError(error: unknown, fromPoll: boolean): void {
    if (fromPoll) this.applySession(null);
    if (error instanceof HttpErrorResponse && error.status === 403) {
      this.blocked.set(true);
      this.applySession(null);
      this.error.set('Tu rol no permite vincular WhatsApp. Contacta a quien administra tu empresa.');
      return;
    }
    const code = error instanceof HttpErrorResponse && typeof error.error?.error_code === 'string'
      ? error.error.error_code as string
      : '';
    const known = code ? errorMessages.find((entry) => code.endsWith(entry.code)) : undefined;
    if (known) {
      if (known.stopPolling) {
        this.blocked.set(true);
        this.applySession(null);
      }
      this.error.set(known.message);
      return;
    }
    this.error.set(fromPoll
      ? 'No pudimos consultar el conector. Reintenta en unos segundos.'
      : 'No pudimos completar la acción en WhatsApp. Reintenta en unos segundos.');
  }

  private applySession(session: WhatsAppSession | null): void {
    clearTimeout(this.qrExpiryTimer);
    const remaining = Date.parse(session?.diagnostics?.qr_expires_at ?? '') - Date.now();
    if (!session?.qr || session.status !== 'qr_pending' || !(remaining > 0)) {
      this.session.set(session ? { ...session, qr: undefined } : null);
      return;
    }
    this.session.set(session);
    this.qrExpiryTimer = setTimeout(() => {
      if (this.session() === session) this.session.set({ ...session, qr: undefined });
    }, remaining);
  }
}
