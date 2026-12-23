import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import { mkdtemp, readdir, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { SessionNotConnectedError, WhatsAppConnection } from "../dist/connection.js";
import { createHttpServer } from "../dist/http.js";
import { IdempotencyCache, IdempotencyConflictError } from "../dist/idempotency.js";
import { PipelineHttpError, tenantIngest } from "../dist/ingest.js";

// The same credential for every caller: who may call what has its own test.
const callers = token => ({ auth: token, operational: token, operator: token });

const token = "t".repeat(40);
const auth = { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
const idle = { start: async () => {}, snapshot: () => ({ status: "disconnected" }) };

async function listen(t, server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  return `http://127.0.0.1:${server.address().port}`;
}

function replySession(sendHumanReply) {
  return { ...idle, stop: async () => {}, sendHumanReply };
}

function post(url, body, headers = auth) {
  return fetch(url, { method: "POST", headers, body: JSON.stringify(body) });
}

test("a retried human reply with the same idempotency key is sent once", async (t) => {
  const sends = [];
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const session = replySession(async (phone, text) => {
    sends.push({ phone, text });
    await gate;
    return { provider_message_id: `wa-${sends.length}` };
  });
  const base = await listen(t, createHttpServer(idle, callers(token), () => session));
  const url = `${base}/internal/baileys/tenants/7/messages`;
  const body = { phone: "+56 9 1111 2222", text: "Hola", idempotency_key: "outbox:41" };

  // The retry arrives while the first attempt still waits for WhatsApp (worker timeout < provider ack).
  const first = post(url, body);
  await new Promise(resolve => setTimeout(resolve, 50));
  const second = post(url, body);
  await new Promise(resolve => setTimeout(resolve, 50));
  release();
  const responses = await Promise.all([first, second]);
  for (const response of responses) {
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { status: "sent", provider_message_id: "wa-1" });
  }
  // A late retry after completion is answered from the cache.
  const late = await post(url, body);
  assert.deepEqual(await late.json(), { status: "sent", provider_message_id: "wa-1" });
  assert.equal(sends.length, 1);
  assert.deepEqual(sends[0], { phone: "56911112222", text: "Hola" });

  // Keys are scoped per tenant.
  const other = await post(`${base}/internal/baileys/tenants/8/messages`, body);
  assert.equal(other.status, 200);
  assert.equal(sends.length, 2);

  // Reusing a key for another payload is refused and nothing is sent.
  const conflict = await post(url, { ...body, text: "Otro texto" });
  assert.equal(conflict.status, 409);
  assert.deepEqual(await conflict.json(), { error: "idempotency_key_reused", sent: false, retryable: false });
  assert.equal(sends.length, 2);

  // Without a key the endpoint keeps its previous, non-deduplicated contract.
  await post(url, { phone: body.phone, text: body.text });
  await post(url, { phone: body.phone, text: body.text });
  assert.equal(sends.length, 4);
});

test("an idempotent reply may be retried only when the first attempt definitely did not send", async (t) => {
  let attempts = 0;
  let mode = "disconnected";
  const session = replySession(async () => {
    attempts++;
    if (mode === "disconnected") throw new SessionNotConnectedError("not connected");
    if (mode === "unknown") throw new Error("provider acknowledgement timed out");
    return { provider_message_id: "wa-ok" };
  });
  const base = await listen(t, createHttpServer(idle, callers(token), () => session));
  const url = `${base}/internal/baileys/tenants/7/messages`;

  const notSent = await post(url, { phone: "56911112222", text: "Hola", idempotency_key: "k1" });
  assert.equal(notSent.status, 409);
  assert.deepEqual(await notSent.json(), { error: "session_not_connected", sent: false, retryable: true });
  mode = "ok";
  const retried = await post(url, { phone: "56911112222", text: "Hola", idempotency_key: "k1" });
  assert.equal(retried.status, 200);
  assert.equal(attempts, 2);

  mode = "unknown";
  const unknown = await post(url, { phone: "56911112222", text: "Hola", idempotency_key: "k2" });
  assert.equal(unknown.status, 502);
  assert.deepEqual(await unknown.json(), { error: "whatsapp_send_failed", sent: null, retryable: true });
  mode = "ok";
  // The outcome of k2 is unknown: a retry must not hand the text to WhatsApp again.
  const blind = await post(url, { phone: "56911112222", text: "Hola", idempotency_key: "k2" });
  assert.equal(blind.status, 502);
  assert.equal(attempts, 3);
});

test("human reply payloads are validated before any session is touched", async (t) => {
  let resolved = 0;
  const base = await listen(t, createHttpServer(idle, callers(token), () => {
    resolved++;
    return replySession(async () => ({ provider_message_id: "wa" }));
  }));
  const url = `${base}/internal/baileys/tenants/7/messages`;
  const invalid = [
    { phone: "12", text: "Hola" },
    { phone: "0123456789", text: "Hola" },
    { phone: "1234567890123456", text: "Hola" },
    { phone: 56911112222, text: "Hola" },
    { phone: "56911112222", text: "   " },
    { phone: "56911112222", text: "x".repeat(4097) },
    { phone: "56911112222", text: "Hola", idempotency_key: 41 },
    { phone: "56911112222", text: "Hola", idempotency_key: "" },
    { phone: "56911112222", text: "Hola", idempotency_key: "with space" }
  ];
  for (const body of invalid) {
    const response = await post(url, body);
    assert.equal(response.status, 422, JSON.stringify(body));
  }
  const malformed = await fetch(url, { method: "POST", headers: auth, body: "{" });
  assert.equal(malformed.status, 422);
  const huge = await fetch(url, { method: "POST", headers: auth, body: JSON.stringify({ text: "x".repeat(70_000) }) });
  assert.equal(huge.status, 413);
  assert.equal(resolved, 0);
});

test("read-only calls never allocate a tenant session", async (t) => {
  const calls = [];
  const created = new Map();
  const base = await listen(t, createHttpServer(idle, callers(token), (id, create) => {
    calls.push([id, create]);
    if (!create) return created.get(id);
    const session = { ...idle, stop: async () => {}, snapshot: () => ({ status: "connecting" }) };
    created.set(id, session);
    return session;
  }));
  const session = `${base}/internal/baileys/tenants/9/session`;

  const state = await fetch(session, { headers: auth });
  assert.equal(state.status, 200);
  assert.deepEqual(await state.json(), { status: "disconnected" });
  const reply = await post(`${base}/internal/baileys/tenants/9/messages`, { phone: "56911112222", text: "Hola" });
  assert.equal(reply.status, 409);
  assert.deepEqual(await reply.json(), { error: "session_not_connected", sent: false, retryable: true });
  assert.equal(created.size, 0);

  assert.equal((await fetch(session, { method: "POST", headers: auth })).status, 200);
  assert.deepEqual(await (await fetch(session, { headers: auth })).json(), { status: "connecting" });
  assert.deepEqual(calls, [["9", false], ["9", false], ["9", true], ["9", false]]);
});

test("routing ignores query strings, answers 405 with Allow and propagates a safe request id", async (t) => {
  const base = await listen(t, createHttpServer(idle, callers(token), () => replySession(async () => ({}))));
  const health = await fetch(`${base}/health?probe=1`, { headers: { "X-Request-ID": "probe-1" } });
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: "ok", service: "kronflow-baileys" });
  assert.equal(health.headers.get("x-request-id"), "probe-1");

  const unsafe = await fetch(`${base}/health`, { headers: { "X-Request-ID": "bad id\twith spaces" } });
  assert.match(unsafe.headers.get("x-request-id"), /^[0-9a-f-]{36}$/);

  // Authentication still comes before routing for every internal path.
  assert.equal((await fetch(`${base}/internal/baileys/tenants/7/session`, { method: "PUT" })).status, 401);
  const put = await fetch(`${base}/internal/baileys/tenants/7/session?x=1`, { method: "PUT", headers: auth });
  assert.equal(put.status, 405);
  assert.equal(put.headers.get("allow"), "GET, POST, DELETE");
  const getMessages = await fetch(`${base}/internal/baileys/tenants/7/messages`, { headers: auth });
  assert.equal(getMessages.status, 405);
  assert.equal(getMessages.headers.get("allow"), "POST");
  assert.equal((await fetch(`${base}/internal/baileys/session/start`, { headers: auth })).status, 405);
  assert.equal((await fetch(`${base}/internal/baileys/tenants/0/session`, { headers: auth })).status, 404);
  assert.equal((await fetch(`${base}/internal/baileys/tenants/7/session/extra`, { headers: auth })).status, 404);
});

test("close keeps linked credentials for the next process while stop unlinks them", async () => {
  async function linked() {
    const directory = await mkdtemp(join(tmpdir(), "kronflow-baileys-"));
    await writeFile(join(directory, "creds.json"), "{\"registered\":true}");
    const ev = new EventEmitter();
    let ended = 0;
    const connection = new WhatsAppConnection(directory, undefined, async () => ({
      socket: { ev, end: () => { ended++; } },
      saveCreds: async () => { await new Promise(resolve => setTimeout(resolve, 30)); saved++; }
    }));
    let saved = 0;
    await connection.start();
    ev.emit("connection.update", { connection: "open" });
    ev.emit("creds.update", {});
    return { directory, connection, ended: () => ended, saved: () => saved };
  }

  const closing = await linked();
  await closing.connection.close();
  assert.equal(closing.ended(), 1);
  assert.equal(closing.saved(), 1, "close waits for the queued credential write");
  assert.deepEqual(await readdir(closing.directory), ["creds.json"]);

  const stopping = await linked();
  await stopping.connection.stop();
  assert.equal(stopping.saved(), 1);
  await assert.rejects(readdir(stopping.directory), { code: "ENOENT" });
});

test("pipeline failures carry the downstream status and every hop sends a request id", async (t) => {
  const seen = [];
  const operational = createServer((req, res) => {
    seen.push(req.headers["x-request-id"]);
    res.writeHead(503, { "Content-Type": "application/json" });
    res.end("{}");
  });
  const base = await listen(t, operational);
  const ingest = tenantIngest("15", { operational: token, agent: token }, base, base);
  const message = {
    external_message_id: "baileys:12025550138:A1", provider_message_id: "A1", external_thread_id: "12025550138",
    phone: "12025550138", direction: "inbound", body: "Hola", channel: "whatsapp", sent_at: new Date().toISOString()
  };
  await assert.rejects(ingest(message, async () => {}), (error) => {
    assert.ok(error instanceof PipelineHttpError);
    assert.equal(error.status, 503);
    return true;
  });
  assert.equal(seen.length, 1);
  assert.match(seen[0], /^[0-9a-f-]{36}$/);
});

test("the idempotency cache is bounded and expires entries", async () => {
  let now = 0;
  const cache = new IdempotencyCache(() => false, 2, 1000, () => now);
  let effects = 0;
  const effect = async () => ++effects;
  assert.equal(await cache.run("a", "p", effect), 1);
  assert.equal(await cache.run("b", "p", effect), 2);
  assert.equal(await cache.run("c", "p", effect), 3);
  assert.equal(cache.size, 2);
  assert.equal(await cache.run("a", "p", effect), 4, "oldest entry was evicted at capacity");
  await assert.rejects(cache.run("a", "other", effect), IdempotencyConflictError);
  now = 1001;
  assert.equal(await cache.run("a", "other", effect), 5, "expired entries no longer pin their payload");
  assert.equal(cache.size, 1);
});

test("the WhatsApp Web revision is cached and falls back without blocking pairing", async () => {
  const { WaVersionResolver } = await import("../dist/wa-version.js");
  let now = 0;
  let calls = 0;
  let mode = "ok";
  const resolver = new WaVersionResolver(async () => {
    calls++;
    if (mode === "fail") throw new Error("network");
    if (mode === "bundled") return { version: [2, 3000, 1], isLatest: false };
    return { version: [2, 3000, 1058553056], isLatest: true };
  }, () => now);

  const [a, b] = await Promise.all([resolver.resolve(), resolver.resolve()]);
  assert.deepEqual(a, [2, 3000, 1058553056]);
  assert.deepEqual(b, a);
  assert.equal(calls, 1, "concurrent sockets share one lookup");
  assert.deepEqual(await resolver.resolve(), a);
  assert.equal(calls, 1, "cached within the refresh window");

  now = 7 * 60 * 60 * 1000;
  mode = "fail";
  assert.deepEqual(await resolver.resolve(), a, "a failed refresh keeps the last known revision");
  assert.equal(calls, 2);

  const fresh = new WaVersionResolver(async () => { throw new Error("offline"); });
  assert.equal(await fresh.resolve(), undefined, "no revision means Baileys uses its bundled default");
  mode = "bundled";
  const stale = new WaVersionResolver(async () => ({ version: [2, 3000, 1], isLatest: false }));
  assert.equal(await stale.resolve(), undefined);
});
