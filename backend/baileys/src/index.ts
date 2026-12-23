import { existsSync, readFileSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { WhatsAppConnection } from "./connection.js";
import { createHttpServer } from "./http.js";
import { operationalIngest, PipelineHttpError, tenantIngest } from "./ingest.js";
import { errorFields, logger } from "./logger.js";

process.umask(0o077);
const directory = process.env.BAILEYS_SESSIONS_DIR || "./sessions";
/** Value of NAME or content of the file in NAME_FILE. */
function secret(name: string) {
  const file = process.env[`${name}_FILE`];
  const value = (process.env[name] || (file ? readFileSync(file, "utf8") : "")).trim();
  if (!value) throw new Error(`Set ${name} or ${name}_FILE`);
  return value;
}

// One credential per pair of services: two sent and three received.
const tokens = { operational: secret("BAILEYS_INTERNAL_TOKEN"), agent: secret("AGENT_SERVICE_TOKEN") };
const callers = {
  auth: secret("AUTH_CALLER_TOKEN"), operational: secret("OPERATIONAL_CALLER_TOKEN"), operator: secret("OPERATOR_TOKEN")
};
const operational = process.env.OPERATIONAL_SERVICE_URL || "http://operational:8001";
const agent = process.env.AGENT_CORE_URL || "http://agent:8002";
const port = Number(process.env.PORT || 3001);
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("PORT must be a TCP port number");

// The single-session lab connector keeps its credentials apart from the per-tenant directories. Volumes
// created before this split hold them at the root, so an existing root session is reused in place.
const legacyDirectory = existsSync(join(directory, "creds.json")) ? directory : join(directory, "legacy");
const legacy = new WhatsAppConnection(legacyDirectory, operationalIngest(process.env));
const sessions = new Map<string, WhatsAppConnection>();

function tenantSession(id: string) {
  let session = sessions.get(id);
  if (!session) {
    session = new WhatsAppConnection(
      join(directory, `tenant-${id}`), tenantIngest(id, tokens, operational, agent), undefined, () => canConnect(id), true, id
    );
    sessions.set(id, session);
  }
  return session;
}

async function canConnect(id: string) {
  const response = await fetch(new URL("/api/v1/ingest/whatsapp/runtime-ready", operational), {
    headers: { "X-KronFlow-Tenant": id, "X-Baileys-Token": tokens.operational },
    redirect: "error",
    signal: AbortSignal.timeout(5000)
  });
  if (!response.ok) {
    // 403 (suspended) and 404 (not provisioned) mean the workspace cannot take traffic yet; anything
    // else (401 bad bridge token, 429, 5xx) is a connector or Operational failure, not a workspace state.
    if (response.status === 403 || response.status === 404) return false;
    throw new PipelineHttpError(response.status);
  }
  const json = await response.json();
  return json.data?.durable_turns_ready === true && json.data?.provider_receipts_ready === true &&
    json.data?.ordered_consent_ready === true;
}

// Read-only calls (GET session, human replies) never allocate state for a tenant that is not linked here.
const metricsEnabled = (process.env.METRICS_ENABLED || "true").toLowerCase() !== "false";
const server = createHttpServer(
  legacy, callers, (id, create) => create ? tenantSession(id) : sessions.get(id),
  metricsEnabled ? () => [...sessions.values()].map(session => session.snapshot().status) : undefined
);
// Bounded request lifetimes: internal callers time out at 12–15 s, so idle sockets must not pile up.
server.headersTimeout = 15_000;
server.requestTimeout = 90_000;
server.keepAliveTimeout = 5_000;
server.listen(port, process.env.BAILEYS_BIND_HOST || "127.0.0.1", () => {
  logger.info({ port }, "WhatsApp connector listening");
});

async function restoreSessions() {
  const names = await readdir(directory).catch(() => []);
  for (const name of names) {
    const tenant = /^tenant-([1-9][0-9]{0,14})$/.exec(name);
    if (!tenant) continue;
    try {
      const state = JSON.parse(await readFile(join(directory, name, "creds.json"), "utf8"));
      if (state.registered === true) await tenantSession(tenant[1]).start();
    } catch (error) {
      // A pairing that never completed leaves a directory without credentials: nothing to restore.
      if ((error as NodeJS.ErrnoException)?.code === "ENOENT") {
        logger.debug({ tenant_id: tenant[1] }, "Skipping a WhatsApp session that was never linked");
        continue;
      }
      logger.warn({ tenant_id: tenant[1], ...errorFields(error) }, "Could not restore a WhatsApp session");
    }
  }
}

let shuttingDown = false;
async function shutdown(signal: string) {
  if (shuttingDown) return;
  shuttingDown = true;
  logger.info({ signal }, "Shutting down WhatsApp connector");
  const deadline = setTimeout(() => {
    logger.error("Shutdown deadline exceeded");
    process.exit(1);
  }, 15_000);
  deadline.unref();
  server.close();
  server.closeIdleConnections();
  // Credentials stay on disk: the next process restores every linked session.
  const results = await Promise.allSettled([legacy, ...sessions.values()].map(session => session.close()));
  const failed = results.filter(result => result.status === "rejected").length;
  if (failed) logger.error({ failed }, "Some WhatsApp sessions did not close cleanly");
  process.exit(failed ? 1 : 0);
}

process.once("SIGTERM", () => void shutdown("SIGTERM"));
process.once("SIGINT", () => void shutdown("SIGINT"));

void restoreSessions();
