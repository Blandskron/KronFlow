import { HttpErrorResponse } from '@angular/common/http';

/**
 * User-facing Spanish message for a failed call to the agent service. The service answers
 * in English (or with internal details); only the status decides what the user reads.
 * `overrides` lets each flow explain statuses that mean something specific to it.
 */
export function agentErrorMessage(
  error: unknown,
  fallback: string,
  overrides: Partial<Record<number, string>> = {}
): string {
  if (!(error instanceof HttpErrorResponse)) {
    return fallback;
  }
  const specific = overrides[error.status];
  if (specific) {
    return specific;
  }
  switch (error.status) {
    case 0:
      return 'No se pudo conectar con el servicio de IA. Verifica tu conexión e intenta nuevamente.';
    case 401:
      return 'Tu sesión expiró. Vuelve a iniciar sesión para continuar.';
    case 403:
      return 'No tienes permiso para esta acción o tu espacio de trabajo no está activo.';
    case 413:
      return 'El contenido supera el tamaño máximo permitido.';
    case 429:
      return 'Hay demasiadas solicitudes en este momento. Espera unos segundos e intenta nuevamente.';
    case 502:
    case 503:
    case 504:
      return 'El servicio de IA no está disponible en este momento. Intenta nuevamente en unos minutos.';
    default:
      return fallback;
  }
}
