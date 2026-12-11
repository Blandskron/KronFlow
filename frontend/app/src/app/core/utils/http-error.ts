import { HttpErrorResponse } from '@angular/common/http';

interface ErrorEnvelope {
  error?: { message?: string; code?: string };
  detail?: string;
  message?: string;
}

/**
 * Extracts a safe, user-facing Spanish error message from any HTTP or runtime error.
 */
export function extractHttpErrorMessage(error: unknown, fallback = 'Ocurrió un error inesperado. Intenta nuevamente.'): string {
  if (error instanceof HttpErrorResponse) {
    const body = error.error;
    if (typeof body === 'string' && body.trim() && !/<[a-z!/]/i.test(body)) {
      return body.trim();
    }
    if (body && typeof body === 'object') {
      const envelope = body as ErrorEnvelope;
      const candidate = envelope.error?.message ?? envelope.detail ?? envelope.message;
      if (typeof candidate === 'string' && candidate.trim()) {
        return candidate.trim();
      }
    }
    if (error.status === 0) {
      return 'No se pudo conectar con el servidor. Verifica tu conexión.';
    }
  }

  if (error instanceof Error && error.message.trim()) {
    return error.message.trim();
  }

  return fallback;
}

export type HttpFailureKind = 'offline' | 'forbidden' | 'unauthorized' | 'not_found' | 'conflict' | 'unavailable' | 'invalid' | 'unknown';

/** Classifies an HTTP failure so views can render the matching state (error, forbidden, offline…). */
export function classifyHttpError(error: unknown): HttpFailureKind {
  if (!(error instanceof HttpErrorResponse)) {
    return 'unknown';
  }
  if (error.status === 0) {
    return typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'unavailable';
  }
  if (error.status === 401) return 'unauthorized';
  if (error.status === 403) return 'forbidden';
  if (error.status === 404) return 'not_found';
  if (error.status === 409 || error.status === 412) return 'conflict';
  if (error.status === 400 || error.status === 422) return 'invalid';
  if (error.status >= 500) return 'unavailable';
  return 'unknown';
}
