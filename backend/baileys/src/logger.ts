import pino from "pino";

/**
 * Structured JSON logger for the connector. Never log phone numbers, JIDs, message bodies, QR values or
 * tokens: tenant ids, request ids, statuses and error class names are enough to correlate with Operational.
 */
export const logger = pino({
  base: { service: "kronflow-baileys" },
  level: process.env.LOG_LEVEL || "info",
  redact: { paths: ["phone", "jid", "text", "qr", "token", "authorization"], remove: true }
});

/** Class name plus, for pipeline HTTP failures, the downstream status: safe, non-personal diagnostics. */
export function errorFields(error: unknown) {
  const type = error instanceof Error ? (error.constructor?.name || error.name) : typeof error;
  const status = (error as { status?: unknown } | undefined)?.status;
  return typeof status === "number" ? { err_type: type, downstream_status: status } : { err_type: type };
}
