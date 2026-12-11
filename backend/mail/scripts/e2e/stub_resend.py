# ruff: noqa: SIM115 - disposable test harness
"""HTTPS stand-in for api.resend.com: records requests, never sends mail.

Behaviour by recipient: fail-once@... -> 503 the first time; reject@... -> 422; slow@... -> sleeps.
Honours Idempotency-Key like Resend (same key -> same id).
"""
import datetime
import ipaddress
import json
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

out_dir, port = sys.argv[1], int(sys.argv[2])
key = ec.generate_private_key(ec.SECP256R1())
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=2))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256()))
open(f"{out_dir}/cert.pem", "wb").write(cert.public_bytes(serialization.Encoding.PEM))
open(f"{out_dir}/key.pem", "wb").write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

log, ids, failed_once, lock = [], {}, set(), threading.Lock()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        if self.path == "/__log":
            with lock: return self._json(200, log)
        self._json(404, {})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        idem = self.headers.get("Idempotency-Key")
        to = body.get("to", [""])[0]
        with lock:
            log.append({"idem": idem, "to": body.get("to"), "reply_to": body.get("reply_to"), "from": body.get("from"), "auth": self.headers.get("Authorization", "")[:7]})
            if to.startswith("reject@"): return self._json(422, {"message": "invalid"})
            if to.startswith("fail-once@") and idem not in failed_once:
                failed_once.add(idem); return self._json(503, {"message": "busy"})
        if to.startswith("slow@"): time.sleep(1.0)
        with lock:
            ids.setdefault(idem, f"re_{len(ids) + 1}")
            return self._json(200, {"id": ids[idem]})

srv = ThreadingHTTPServer(("127.0.0.1", port), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(f"{out_dir}/cert.pem", f"{out_dir}/key.pem")
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
print("ready", flush=True)
srv.serve_forever()
