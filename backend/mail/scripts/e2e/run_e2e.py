# ruff: noqa: S110, BLE001, SIM115, PLW1510, C408 - disposable test harness
"""E2E: real uvicorn mail + real Redis (Docker) + HTTPS Resend stub, driven by the real auth and operational clients.

No mail leaves the machine: Resend is replaced by ``stub_resend.py`` (self-signed HTTPS on 127.0.0.1).
Needs Docker (``redis:7``), the auth and operational dependencies and ``cryptography``.
Run from the repository root:

    python backend/mail/scripts/e2e/run_e2e.py . <empty work dir>

All credentials below are synthetic and only valid for this disposable run.
"""
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
import urllib.request
from types import SimpleNamespace

REPO = os.path.abspath(sys.argv[1]); OUT = os.path.abspath(sys.argv[2])
# Work from the scratch dir so no service settings pick up a private .env from the checkout.
os.chdir(OUT)
MAIL = f"{REPO}/backend/mail"; AUTH = f"{REPO}/backend/auth"; OPS = f"{REPO}/backend/operational"
REDIS_PORT, STUB_PORT, MAIL_PORT = 56379, 58443, 58025
GW = f"http://127.0.0.1:{MAIL_PORT}"
AUTH_KEY, OPS_KEY = "e2e-auth-client-key", "e2e-operational-client-key"
WH_SECRET = "whsec_" + base64.b64encode(b"e2e-webhook-signing-key-32-bytes").decode()
results = []

def check(name, cond, detail=""):
    results.append((name, bool(cond))); print(("PASS" if cond else "FAIL"), name, detail, flush=True)

def http(method, path, body=None, headers=None):
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(GW + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r: return r.status, json.loads(r.read() or b"null"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"null"), {k.lower(): v for k, v in e.headers.items()}

def stub_log():
    import ssl
    ctx = ssl.create_default_context(cafile=f"{OUT}/cert.pem")
    with urllib.request.urlopen(f"https://127.0.0.1:{STUB_PORT}/__log", context=ctx) as r: return json.loads(r.read())

def wait(url_fn, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if url_fn(): return True
        except Exception: pass
        time.sleep(0.3)
    return False

env = dict(os.environ, APP_ENV="production", PORT=str(MAIL_PORT), REDIS_URL=f"redis://127.0.0.1:{REDIS_PORT}/1",
    RESEND_BASE_URL=f"https://127.0.0.1:{STUB_PORT}", RESEND_API_KEY="e2e-resend-test-key", SSL_CERT_FILE=f"{OUT}/cert.pem",
    RESEND_WEBHOOK_SECRET=WH_SECRET,
    EMAIL_SENDERS_JSON=json.dumps({"kronflow": {"from": "KronFlow <no-reply@example.com>"}}),
    INTERNAL_CLIENTS_JSON=json.dumps({"auth": {"api_key": AUTH_KEY, "allowed_senders": ["kronflow"]},
                                      "operational": {"api_key": OPS_KEY, "allowed_senders": ["kronflow"]}}))

def start_mail():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(MAIL_PORT)],
        cwd=MAIL, env=env, stdout=open(f"{OUT}/mail.log", "a"), stderr=subprocess.STDOUT)
    assert wait(lambda: http("GET", "/health")[0] == 200), "mail did not start"
    return p

subprocess.run(["docker", "rm", "-f", "kronflow-mail-e2e-redis"], capture_output=True)
subprocess.run(["docker", "run", "-d", "--rm", "--name", "kronflow-mail-e2e-redis", "-p", f"127.0.0.1:{REDIS_PORT}:6379", "redis:7"], check=True, capture_output=True)
stub = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "stub_resend.py"), OUT, str(STUB_PORT)], stdout=subprocess.PIPE, text=True)
assert stub.stdout.readline().strip() == "ready"
mail = None
try:
    time.sleep(1)
    mail = start_mail()
    s, body, _ = http("GET", "/ready"); check("ready with real Redis + provider config", s == 200, body)

    # --- auth: real EmailGatewayBackend through Django ---
    auth_env = dict(os.environ, DJANGO_DEBUG="True", JWT_PRIVATE_KEY_PATH="keys/jwt_private.pem", JWT_PUBLIC_KEY_PATH="keys/jwt_public.pem",
        EMAIL_BACKEND="apps.shared.email_backend.EmailGatewayBackend", MAIL_GATEWAY_URL=GW, MAIL_INTERNAL_API_KEY=AUTH_KEY, MAIL_SENDER_KEY="kronflow", EMAIL_TIMEOUT="10")
    code = ("from django.core.mail import EmailMultiAlternatives\n"
            "m = EmailMultiAlternatives('Verifica tu correo', 'texto', 'ignored@example.com', ['Persona <signup@example.com>'])\n"
            "m.attach_alternative('<p>html</p>', 'text/html')\n"
            "print('SENT', m.send())\n"
            "from apps.shared.email_backend import EmailGatewayError\n"
            "from django.core.mail import send_mail\n"
            "try:\n  send_mail('x', 'y', 'f@example.com', ['reject@example.com'])\nexcept EmailGatewayError as e:\n  print('REJECTED', e)\n")
    r = subprocess.run([sys.executable, "manage.py", "shell", "-c", code], cwd=AUTH, env=auth_env, capture_output=True, text=True, timeout=120)
    check("auth backend delivers through gateway", "SENT 1" in r.stdout, r.stdout.strip()[-200:] + r.stderr[-300:])
    check("auth surfaces provider rejection as EmailGatewayError (HTTP 422)", "REJECTED Email gateway returned HTTP 422" in r.stdout)
    sent = [e for e in stub_log() if e["to"] == ["signup@example.com"]]
    check("Resend got one auth message with auth-scoped key", len(sent) == 1 and sent[0]["idem"].startswith("auth:kronflow-"), sent)

    # --- operational: real StdlibOutboxTransport ---
    sys.path.insert(0, OPS)
    from app.services.outbox_dispatcher import StdlibOutboxTransport, _is_definitive_4xx
    t = StdlibOutboxTransport(SimpleNamespace(mail_gateway_url=GW, mail_internal_api_key=OPS_KEY, worker_http_timeout_seconds=15.0))
    args = dict(sender_key="kronflow", to=["lead@example.com"], subject="Campaña\r\nX", text="hola", html="<p>hola</p>", idempotency_key="outbox:7:job-key-e2e", reply_to="ventas@tenant.example.com")
    a = t.send_email(**args); b = t.send_email(**args)
    check("operational send 200", a.status_code == 200 and a.body["duplicate"] is False, a)
    check("operational retry replays same message_id (Redis idempotency)", b.status_code == 200 and b.body["duplicate"] is True and b.body["message_id"] == a.body["message_id"], b)
    ops_msgs = [e for e in stub_log() if e["to"] == ["lead@example.com"]]
    check("Resend called once; tenant reply_to forwarded", len(ops_msgs) == 1 and ops_msgs[0]["reply_to"] == "ventas@tenant.example.com", ops_msgs)
    c = t.send_email(**{**args, "text": "otro"})
    check("reused key with other content -> definitive 422", c.status_code == 422 and _is_definitive_4xx(c.status_code) and c.body["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED", c)
    d = t.send_email(**{**args, "to": ["fail-once@example.com"], "idempotency_key": "outbox:8:job-key-e2e"})
    check("transient Resend 503 retried inside the gateway", d.status_code == 200, d)
    e = t.send_email(**{**args, "to": ["reject@example.com"], "idempotency_key": "outbox:9:job-key-e2e"})
    check("Resend 422 -> gateway 422 -> worker treats as definitive", e.status_code == 422 and _is_definitive_4xx(e.status_code), e)
    keys = subprocess.run(["docker", "exec", "kronflow-mail-e2e-redis", "redis-cli", "-n", "1", "--scan", "--pattern", "email-gateway:idempotency:*"], capture_output=True, text=True).stdout.split()
    check("idempotency records live in Redis DB 1", "email-gateway:idempotency:operational:outbox:7:job-key-e2e" in keys, keys)
    rejected_key = "email-gateway:idempotency:operational:outbox:9:job-key-e2e"
    check("failed send released its key", rejected_key not in keys)
    ttl = subprocess.run(["docker", "exec", "kronflow-mail-e2e-redis", "redis-cli", "-n", "1", "ttl", "email-gateway:idempotency:operational:outbox:7:job-key-e2e"], capture_output=True, text=True).stdout.strip()
    check("completed record TTL ~24h", 86000 < int(ttl) <= 86400, ttl)

    # --- webhook ---
    payload = json.dumps({"type": "email.bounced", "data": {"email_id": a.body["message_id"], "to": ["lead@example.com"]}}).encode()
    ts = str(int(time.time()))
    sig = "v1," + base64.b64encode(hmac.new(base64.b64decode(WH_SECRET[6:]), f"msg_e2e_1.{ts}.".encode() + payload, hashlib.sha256).digest()).decode()
    h = {"svix-id": "msg_e2e_1", "svix-timestamp": ts, "svix-signature": sig}
    w1 = http("POST", "/api/v1/webhooks/resend", payload, h)
    check("signed webhook accepted", w1[0] == 200 and w1[1]["duplicate"] is False, w1[1])

    # --- restart: state must survive in Redis ---
    mail.terminate(); mail.wait(15)
    mail = start_mail()
    w2 = http("POST", "/api/v1/webhooks/resend", payload, h)
    check("webhook dedup survives restart (Redis)", w2[0] == 200 and w2[1]["duplicate"] is True, w2[1])
    f = t.send_email(**args)
    check("idempotency survives restart (Redis)", f.status_code == 200 and f.body["duplicate"] is True, f)

    # --- correlation id ---
    s, _, hdr = http("POST", "/api/v1/emails/send", {"sender_key": "kronflow", "to": ["trace@example.com"], "subject": "t", "text": "t", "idempotency_key": "trace-key-1"}, {"Authorization": f"Bearer {AUTH_KEY}", "X-Request-ID": "e2e-req-1"})
    check("X-Request-ID echoed", s == 200 and hdr.get("x-request-id") == "e2e-req-1", hdr)

    # --- Redis outage ---
    subprocess.run(["docker", "pause", "kronflow-mail-e2e-redis"], check=True, capture_output=True)
    s1, b1, _ = http("GET", "/ready")
    s2, b2, _ = http("POST", "/api/v1/emails/send", {"sender_key": "kronflow", "to": ["x@example.com"], "subject": "t", "text": "t", "idempotency_key": "outage-key-1"}, {"Authorization": f"Bearer {OPS_KEY}"})
    subprocess.run(["docker", "unpause", "kronflow-mail-e2e-redis"], check=True, capture_output=True)
    check("Redis outage -> /ready 503", s1 == 503 and b1["detail"]["code"] == "STORE_UNAVAILABLE", b1)
    check("Redis outage -> send 503 STORE_UNAVAILABLE (worker retries)", s2 == 503 and b2["detail"]["code"] == "STORE_UNAVAILABLE", b2)
    check("no Resend call during outage", not [e for e in stub_log() if e["to"] == ["x@example.com"]])
    s3, _, _ = http("GET", "/ready"); check("recovers after Redis returns", s3 == 200)

    log_text = open(f"{OUT}/mail.log", encoding="utf-8", errors="replace").read()
    check("mail logs contain no recipient addresses", "lead@example.com" not in log_text and "signup@example.com" not in log_text)
    check("mail logs contain no API keys", AUTH_KEY not in log_text and OPS_KEY not in log_text and "e2e-resend-test-key" not in log_text)
finally:
    if mail: mail.terminate()
    stub.terminate()
    subprocess.run(["docker", "rm", "-f", "kronflow-mail-e2e-redis"], capture_output=True)
passed = sum(ok for _, ok in results)
print(f"\nE2E {passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
