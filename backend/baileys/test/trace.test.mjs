import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createServer } from "node:http";
import test from "node:test";
import { createHttpServer } from "../dist/http.js";
import { tenantIngest } from "../dist/ingest.js";
import { errorFields, messageCorrelationId, safeTraceId } from "../dist/logger.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const phone = "12025550138";
const external = `baileys:${phone}:3EB0ABCDEF`;

async function listen(t, server) {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  return `http://127.0.0.1:${server.address().port}`;
}

test("a message keeps one correlation id through admission, a restart, the agent and the send", async (t) => {
  const seen = [];
  let agentStatus = 200;
  const url = await listen(t, createServer(async (req, res) => {
    for await (const _ of req);
    const step = req.url.split("?")[0].split("/").at(-1);
    seen.push({ step, request: req.headers["x-request-id"], correlation: req.headers["x-correlation-id"] });
    const turn = { turn_id: 1, claimed: true, claim_token: "synthetic", input_body: "Hola", phone,
      external_thread_id: phone, reply_body: null };
    const data = {
      consent: { consentimiento_datos: true },
      enqueue: { disposition: "accepted", turn_id: 1 },
      next: { job: { ...turn, state: "generating", recipient_jid: `${phone}@s.whatsapp.net`, external_message_id: external } },
      15: { reply: { content: "Respuesta" } },
      prepare: { ...turn, state: "prepared", reply_body: "Respuesta" },
      "begin-send": { ...turn, state: "sending" },
      complete: { state: "completed" },
      release: { state: "received" }
    }[step];
    res.statusCode = step === "15" ? agentStatus : 200;
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({ data }));
  }));
  const message = { external_message_id: external, provider_message_id: "3EB0ABCDEF", external_thread_id: phone,
    phone, direction: "inbound", body: "Hola", channel: "whatsapp", sent_at: "2026-12-22T00:00:00.000Z" };
  await tenantIngest("15", "synthetic", url, url)(message, async () => {}, () => true,
    { accountKey: "a".repeat(64), recipientJid: `${phone}@s.whatsapp.net`, admitted() {} });
  // A new handler stands for the process that starts after a restart.
  const resumed = tenantIngest("15", "synthetic", url, url);
  const resume = (_phone, _jid, run) => run(async () => ({ provider_message_id: "OUT" }), () => true, "OUT");
  assert.equal(await resumed.recoverNext("a".repeat(64), resume), true);

  const expected = messageCorrelationId("15", external);
  assert.deepEqual(seen.map(call => call.step), ["consent", "enqueue", "next", "15", "prepare", "begin-send", "complete"]);
  // Asking for work belongs to no message yet.
  assert.ok(seen.filter(call => call.step !== "next").every(call => call.correlation === expected));
  assert.equal(new Set(seen.map(call => call.request)).size, seen.length);

  agentStatus = 503;
  await assert.rejects(resumed.recoverNext("a".repeat(64), resume), error => {
    assert.deepEqual(errorFields(error), { err_type: "PipelineHttpError", downstream_status: 503, correlation_id: expected });
    return true;
  });
});

test("the derived id ignores the phone number and malformed ids are refused", () => {
  const id = messageCorrelationId("15", external);
  assert.match(id, UUID);
  assert.equal(messageCorrelationId("15", `baileys:19995550000:3EB0ABCDEF`), id);
  assert.notEqual(messageCorrelationId("16", external), id);
  for (const missing of [undefined, null, "", "other"]) assert.match(messageCorrelationId("15", missing), UUID);
  for (const bad of [undefined, "", phone, "a b", "a\nb", "ana@example.test", "x".repeat(129)]) assert.equal(safeTraceId(bad), undefined);
  assert.equal(safeTraceId("req-1"), "req-1");
});

test("log lines share the common fields and drop anything not listed", () => {
  const script = `import { logger } from "./dist/logger.js";
    logger.warn({ tenant_id: "7", correlation_id: "c-1", phone: "${phone}", customer: "ana@example.test", nested: { jid: "x" } }, "probe");`;
  const run = spawnSync(process.execPath, ["--input-type=module", "-e", script], { cwd: new URL("..", import.meta.url), encoding: "utf8" });
  const { time, ...line } = JSON.parse(run.stdout);
  assert.deepEqual(line, { level: "WARNING", service: "baileys", tenant_id: "7", correlation_id: "c-1", message: "probe" });
  assert.match(time, /^\d{4}-\d\d-\d\dT[\d:.]+Z$/);
});

test("session metrics are private, count states only and can be disabled", async (t) => {
  const token = "t".repeat(40);
  const headers = { Authorization: `Bearer ${token}` };
  const idle = { snapshot: () => ({ status: "disconnected" }) };
  const base = await listen(t, createHttpServer(idle, token, undefined, () => ["connected", "connected", "pairing_required"]));
  assert.equal((await fetch(`${base}/internal/baileys/metrics`)).status, 401);
  const response = await fetch(`${base}/internal/baileys/metrics`, { headers: { ...headers, "X-Correlation-ID": "op-1" } });
  const text = await response.text();
  assert.equal(response.headers.get("x-correlation-id"), "op-1");
  assert.ok(text.includes('kronflow_whatsapp_sessions{status="connected"} 2\n'));
  assert.ok(text.includes('kronflow_whatsapp_sessions{status="pairing_required"} 1\n'));
  assert.ok(text.includes('kronflow_whatsapp_sessions{status="qr_pending"} 0\n'));
  const disabled = await listen(t, createHttpServer(idle, token));
  assert.equal((await fetch(`${disabled}/internal/baileys/metrics`, { headers })).status, 404);
});
