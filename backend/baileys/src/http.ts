import { randomUUID, timingSafeEqual } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import QRCode from "qrcode";
import {
  CONNECTION_STATUSES,
  ConsentWithdrawnError,
  InactiveWorkspaceError,
  SessionNotConnectedError,
  type WhatsAppConnection,
} from "./connection.js";
import { IdempotencyCache, IdempotencyConflictError } from "./idempotency.js";
import { errorFields, logger, safeTraceId } from "./logger.js";

const MAX_JSON_BODY_BYTES = 64 * 1024;
const MAX_TEXT_LENGTH = 4096;
/** E.164 subscriber number without "+": same rule the inbound normalizer applies. */
const RECIPIENT_PHONE = /^[1-9]\d{6,14}$/;
const IDEMPOTENCY_KEY = /^[\x21-\x7e]{1,200}$/;
const TENANT_ROUTE = /^\/internal\/baileys\/tenants\/([1-9][0-9]{0,14})\/(session|messages)$/;

/** Credentials accepted from each caller: one, or two separated by a space during a rotation. */
export type Callers = Record<"auth" | "operational" | "operator", string>;

/** Who may use each route, and its name for the log: never the URL, which holds the tenant. */
function routeOf(path: string): { name: string; allowed: (keyof Callers)[] } {
  const tenant = TENANT_ROUTE.exec(path);
  if (tenant?.[2] === "session") return { name: "/internal/baileys/tenants/{tenant_id}/session", allowed: ["auth", "operational"] };
  if (tenant) return { name: "/internal/baileys/tenants/{tenant_id}/messages", allowed: ["operational"] };
  const known = ["/internal/baileys/metrics", "/internal/baileys/session", "/internal/baileys/session/start"];
  return { name: known.includes(path) ? path : "unmatched", allowed: ["operator"] };
}

function matches(presented: Buffer, accepted: string) {
  return accepted.split(/\s+/).filter(Boolean).some(token => {
    const expected = Buffer.from(`Bearer ${token}`);
    return presented.length === expected.length && timingSafeEqual(presented, expected);
  });
}

function json(response: ServerResponse, status: number, payload: object, headers: Record<string, string> = {}) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json; charset=utf-8",
    ...headers
  });
  response.end(JSON.stringify(payload));
}

class PayloadTooLargeError extends Error {}
class InvalidJsonError extends Error {}

async function readJsonBody(req: IncomingMessage, maxBytes = MAX_JSON_BODY_BYTES): Promise<Record<string, unknown>> {
  const declared = Number(req.headers["content-length"]);
  if (Number.isFinite(declared) && declared > maxBytes) throw new PayloadTooLargeError("Payload exceeds limit");
  const chunks: Buffer[] = [];
  let total = 0;
  for await (const chunk of req) {
    const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    total += buf.length;
    if (total > maxBytes) {
      throw new PayloadTooLargeError("Payload exceeds limit");
    }
    chunks.push(buf);
  }
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) throw new InvalidJsonError("Empty body");
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new InvalidJsonError("Malformed JSON");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new InvalidJsonError("Expected JSON object");
  }
  return parsed as Record<string, unknown>;
}

type LegacyConnection = Pick<WhatsAppConnection, "start" | "snapshot">;
type TenantConnection = LegacyConnection &
  Pick<WhatsAppConnection, "stop"> &
  Partial<Pick<WhatsAppConnection, "sendHumanReply">>;
/**
 * Returns the tenant's connection. With `create === false` the resolver may return `undefined` for a
 * tenant that has no session in this process, so read-only calls never allocate connector state.
 */
export type TenantResolver = (id: string, create: boolean) => TenantConnection | undefined;
type HumanReply = { provider_message_id: string | undefined };

/** Snapshot of a tenant that never started a session in this process. */
const IDLE_SESSION = { status: "disconnected" as const, qr: undefined, diagnostics: undefined };

async function sessionResponse(connection: LegacyConnection, includeDiagnostics: boolean) {
  const before = connection.snapshot();
  const png = before.qr && before.status === "qr_pending" ? await QRCode.toDataURL(before.qr) : undefined;
  const current = connection.snapshot();
  const qr = current.status === "qr_pending" && current.qr === before.qr &&
    current.diagnostics?.qr_issued_at === before.diagnostics?.qr_issued_at ? png : undefined;
  return { status: current.status, qr, diagnostics: includeDiagnostics ? current.diagnostics : undefined };
}

/** Errors that prove the message was not handed to WhatsApp, so a retry with the same key may send. */
function definitelyNotSent(error: unknown) {
  return error instanceof SessionNotConnectedError || error instanceof ConsentWithdrawnError;
}

export function createHttpServer(
  connection: LegacyConnection,
  callers: Callers,
  resolveTenant?: TenantResolver,
  sessionStatuses?: () => string[]
) {
  for (const [name, accepted] of Object.entries(callers)) {
    if (!accepted.trim() || accepted.trim().split(/\s+/).some(token => token.length < 32)) {
      throw new Error(`The credential of ${name} needs at least 32 characters`);
    }
  }
  const replies = new IdempotencyCache<HumanReply>(definitelyNotSent);

  async function humanReply(req: IncomingMessage, res: ServerResponse, tenant: string, trace: { request_id: string; correlation_id: string }) {
    let body: Record<string, unknown>;
    try {
      body = await readJsonBody(req);
    } catch (error) {
      if (error instanceof PayloadTooLargeError) return json(res, 413, { error: "payload_too_large" });
      return json(res, 422, { error: "invalid_payload" });
    }
    const digits = typeof body.phone === "string" ? body.phone.replace(/\D/g, "") : "";
    const text = typeof body.text === "string" ? body.text.trim() : "";
    const key = body.idempotency_key;
    if (!RECIPIENT_PHONE.test(digits) || !text || text.length > MAX_TEXT_LENGTH ||
        (key !== undefined && key !== null && (typeof key !== "string" || !IDEMPOTENCY_KEY.test(key)))) {
      return json(res, 422, { error: "invalid_message_payload" });
    }
    const session = resolveTenant?.(tenant, false);
    if (!session) return json(res, 409, { error: "session_not_connected", sent: false, retryable: true });
    if (!session.sendHumanReply) return json(res, 503, { error: "whatsapp_session_unavailable" });
    const send = () => session.sendHumanReply!(digits, text);
    try {
      const result = typeof key === "string"
        ? await replies.run(`${tenant}:${key}`, `${digits}\n${text}`, send)
        : await send();
      logger.info({ tenant_id: tenant, ...trace }, "WhatsApp human reply sent");
      return json(res, 200, { status: "sent", provider_message_id: result.provider_message_id ?? null });
    } catch (error) {
      if (error instanceof SessionNotConnectedError) {
        return json(res, 409, { error: "session_not_connected", sent: false, retryable: true });
      }
      if (error instanceof ConsentWithdrawnError) {
        return json(res, 409, { error: "consent_withdrawn", sent: false, retryable: false });
      }
      if (error instanceof IdempotencyConflictError) {
        return json(res, 409, { error: "idempotency_key_reused", sent: false, retryable: false });
      }
      logger.warn({ tenant_id: tenant, ...errorFields(error), ...trace }, "WhatsApp human reply failed");
      return json(res, 502, { error: "whatsapp_send_failed", sent: null, retryable: true });
    }
  }

  return createServer(async (req, res) => {
    const requestId = safeTraceId(req.headers["x-request-id"]) ?? randomUUID();
    const trace = { request_id: requestId, correlation_id: safeTraceId(req.headers["x-correlation-id"]) ?? requestId };
    res.setHeader("X-Request-ID", trace.request_id);
    res.setHeader("X-Correlation-ID", trace.correlation_id);
    let path: string;
    try {
      path = new URL(req.url ?? "/", "http://connector.invalid").pathname;
    } catch {
      return json(res, 400, { error: "bad_request" });
    }

    if (path === "/health") {
      if (req.method !== "GET" && req.method !== "HEAD") return json(res, 405, { error: "method_not_allowed" }, { Allow: "GET, HEAD" });
      return json(res, 200, { status: "ok", service: "kronflow-baileys" });
    }

    const authorization = Buffer.from(req.headers.authorization ?? "");
    const { name: route, allowed } = routeOf(path);
    const names = Object.keys(callers) as (keyof Callers)[];
    // Allowed callers first; any other known one is refused by name.
    const caller = [...allowed, ...names].find(name => matches(authorization, callers[name]));
    const tenant = resolveTenant ? TENANT_ROUTE.exec(path) : null;
    const started = performance.now();
    res.once("finish", () => {
      if (route === "/internal/baileys/metrics" && res.statusCode < 400) return;
      logger.info({
        ...trace, tenant_id: tenant?.[1], caller, method: req.method, route, status: res.statusCode,
        duration_ms: Math.round((performance.now() - started) * 10) / 10
      }, "request_completed");
    });
    if (!caller) return json(res, 401, { error: "unauthorized" });
    if (!allowed.includes(caller)) return json(res, 403, { error: "caller_not_allowed" });

    try {
      if (tenant && tenant[2] === "session") {
        if (!["GET", "POST", "DELETE"].includes(req.method ?? "")) {
          return json(res, 405, { error: "method_not_allowed" }, { Allow: "GET, POST, DELETE" });
        }
        const session = resolveTenant!(tenant[1], req.method !== "GET");
        if (!session) return json(res, 200, IDLE_SESSION);
        if (req.method === "POST") await session.start();
        if (req.method === "DELETE") await session.stop();
        return json(res, 200, await sessionResponse(session, true));
      }
      if (tenant && tenant[2] === "messages") {
        if (req.method !== "POST") return json(res, 405, { error: "method_not_allowed" }, { Allow: "POST" });
        return await humanReply(req, res, tenant[1], trace);
      }
      if (path === "/internal/baileys/metrics" && sessionStatuses) {
        if (req.method !== "GET") return json(res, 405, { error: "method_not_allowed" }, { Allow: "GET" });
        const statuses = sessionStatuses();
        const lines = CONNECTION_STATUSES.map(status =>
          `kronflow_whatsapp_sessions{status="${status}"} ${statuses.filter(item => item === status).length}`);
        res.writeHead(200, { "Cache-Control": "no-store", "Content-Type": "text/plain; charset=utf-8" });
        res.end(["# TYPE kronflow_whatsapp_sessions gauge", ...lines, ""].join("\n"));
        return;
      }
      if (path === "/internal/baileys/session/start") {
        if (req.method !== "POST") return json(res, 405, { error: "method_not_allowed" }, { Allow: "POST" });
        await connection.start();
        const { status } = connection.snapshot();
        return json(res, status === "pairing_required" ? 409 : 202, { status });
      }
      if (path === "/internal/baileys/session") {
        if (req.method !== "GET") return json(res, 405, { error: "method_not_allowed" }, { Allow: "GET" });
        return json(res, 200, await sessionResponse(connection, false));
      }
      return json(res, 404, { error: "not_found" });
    } catch (error) {
      if (error instanceof InactiveWorkspaceError) return json(res, 409, { error: "workspace_inactive" });
      logger.warn({ tenant_id: tenant?.[1], ...errorFields(error), ...trace }, "WhatsApp session request failed");
      return json(res, 503, { error: "whatsapp_session_unavailable" });
    }
  });
}
