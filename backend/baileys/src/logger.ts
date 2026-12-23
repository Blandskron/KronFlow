import { createHash, randomUUID } from "node:crypto";
import pino from "pino";

/** Same rule as `safe_trace_id` in the Python services: digits alone may be a phone number. */
export const safeTraceId = (value: unknown) =>
  typeof value === "string" && /^[A-Za-z0-9._:-]{1,128}$/.test(value) && !/^\d{7,15}$/.test(value) ? value : undefined;

// Closed list: anything else passed to the logger is dropped.
const FIELDS = new Set([
  "request_id", "correlation_id", "tenant_id", "caller", "method", "route", "status", "duration_ms",
  "err_type", "downstream_status", "provider_status", "disconnect_cause", "wa_version", "port", "signal", "failed"
]);

/**
 * Structured JSON logger for the connector. Never log phone numbers, JIDs, message bodies, QR values or
 * tokens: tenant ids, request ids, statuses and error class names are enough to correlate with Operational.
 */
export const logger = pino({
  base: { service: "baileys" },
  level: process.env.LOG_LEVEL || "info",
  // Same field names as the other services.
  messageKey: "message",
  timestamp: () => `,"time":"${new Date().toISOString()}"`,
  formatters: {
    level: label => ({ level: label === "warn" ? "WARNING" : label.toUpperCase() }),
    log: fields => Object.fromEntries(Object.entries(fields).filter(([name]) => FIELDS.has(name)))
  },
  redact: { paths: ["phone", "jid", "text", "qr", "token", "authorization"], remove: true }
});

const failedTraces = new WeakMap<object, string>();

/** Remember which operation an error belongs to: it is logged by the queue, outside that operation. */
export function traceError(error: unknown, correlationId: string) {
  if (error instanceof Error) failedTraces.set(error, correlationId);
  return error;
}

/**
 * One id per WhatsApp message, the same after a redelivery, a restart or a resumed turn. It comes from the
 * provider's random message key, never from the phone number that precedes it in the external id.
 */
export function messageCorrelationId(tenant: string, externalMessageId?: string | null) {
  const key = externalMessageId?.split(":").slice(2).join(":");
  if (!key) return randomUUID();
  const hex = createHash("sha256").update(`${tenant}\n${key}`).digest("hex");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-8${hex.slice(13, 16)}-8${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

/** Class name plus, for pipeline HTTP failures, the downstream status: safe, non-personal diagnostics. */
export function errorFields(error: unknown) {
  const type = error instanceof Error ? (error.constructor?.name || error.name) : typeof error;
  const status = (error as { status?: unknown } | undefined)?.status;
  const correlation = error instanceof Error ? failedTraces.get(error) : undefined;
  return {
    err_type: type,
    ...(typeof status === "number" ? { downstream_status: status } : {}),
    ...(correlation ? { correlation_id: correlation } : {})
  };
}
