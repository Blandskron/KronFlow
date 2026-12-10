import { HttpErrorResponse } from '@angular/common/http';

interface FieldError {
  message?: unknown;
}

/**
 * Message for a failed workflow Studio action.
 *
 * Operational returns compiler findings in the envelope's `errors` (one per node);
 * older builds nested them in `detail.errors`, which is still accepted.
 */
export function workflowErrorMessage(err: HttpErrorResponse, fallback: string): string {
  const body = err.error;
  const messages = (items: unknown): string[] =>
    Array.isArray(items)
      ? items
          .map((item: FieldError | string) => (typeof item === 'string' ? item : item?.message))
          .filter((text): text is string => typeof text === 'string' && text.trim().length > 0)
      : [];

  const findings = messages(body?.errors);
  if (findings.length) {
    return findings.join(' · ');
  }
  const legacy = messages(body?.detail?.errors);
  if (legacy.length) {
    return legacy.join(' · ');
  }
  return typeof body?.detail === 'string' && body.detail.trim() ? body.detail : fallback;
}
