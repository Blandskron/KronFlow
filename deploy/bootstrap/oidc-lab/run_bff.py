"""Chromium, the Angular build and the session backend against real KronIAM.

    python run_bff.py              sign-in, renewal, second factor and sign-out
    python run_bff.py withdrawal   how long a withdrawn access survives in open tabs and answers
    python run_bff.py companies    a new company, its first administrator, its invitations and its roles
"""

import json
import secrets
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from run import CLIENT, docker
from run_apis import APIS, ISSUER, RESOURCES, ROOT, SERVE_DOWN, build, claims, provide, sign_in

APP = "kf-identity-app:lab"
SECOND = "second@example.com"
# One person for each way of losing access, and one who keeps it.
CASES = ("suspended", "deleted", "membership", "role", "plan", "tenant", "everywhere", "authority", "untouched")
PASSKEYS = """
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from audit.services import CLI
from capabilities import services
from capabilities.catalog import CATALOG, PASSKEYS
services.add(CATALOG[PASSKEYS], CLI)
services.activate(CATALOG[PASSKEYS], CLI)
"""
# What a person does with the link that KronIAM sends to their email. This lab sends none.
VERIFY = """
import os, sys, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()
from accounts.models import User
from django.utils import timezone
assert User.objects.filter(email=sys.argv[1]).update(email_verified_at=timezone.now()) == 1
"""
PIPE = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8")


def build_app():
    subprocess.run(
        ["docker", "build", "-q", "-t", APP, "--build-arg", "BFF_PUBLIC_PATH=/bff",
         "--build-arg", "OPERATIONAL_API_PUBLIC_URL=http://127.0.0.1:18092/api/v1",
         "--build-arg", "AGENT_CORE_API_PUBLIC_URL=http://127.0.0.1:18093/api/v1",
         "--build-arg", "API_PUBLIC_URL=http://127.0.0.1:18095/api/v1", str(ROOT / "frontend/app")],
        stdout=subprocess.DEVNULL, check=True,
    )


def certificate():
    """Private key and certificate for the address of the CRM, together. Only its containers receive the key."""
    return docker(
        "run", "--rm", CLIENT, "openssl", "req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1", "-subj", "/CN=crm",
        "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", "/dev/stdout", "-out", "/dev/stdout",
    )


def ask(process, message):
    process.stdin.write(message + "\n")
    process.stdin.flush()
    for line in process.stdout:
        if line.startswith(">"):
            return line[1:].strip()
    raise RuntimeError("Lab services stopped")


def main(script):
    cases = CASES if script == "withdrawal" else ()
    build()
    build_app()
    name = "kf23-" + secrets.token_hex(5)
    started = time.monotonic()
    with ExitStack() as cleanup:
        email, password, clients = provide(cleanup, name)
        network = "container:" + name
        docker("exec", name, "python", "-c", PASSKEYS)
        # The operator learns the subject from the provider, never from an email match.
        person = claims(sign_in(name, email, password, clients)["operational"]["id_token"])
        pem = certificate()
        docker("create", "--rm", "--name", name + "-app", "--network", network, "-e", "PORT=8801", APP)
        docker("cp", str(Path(__file__).with_name("bff.nginx.conf")), f"{name}-app:/etc/nginx/bff.conf")
        cleanup.callback(subprocess.run, ["docker", "rm", "-f", name + "-app"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        docker("start", name + "-app")
        docker("exec", "-i", name + "-app", "sh", "-c", "umask 077; cat > /etc/nginx/lab.pem", data=pem.encode())
        docker("exec", name + "-app", "sh", "-c",
               "mkdir -p /etc/nginx/kronflow.d && mv /etc/nginx/bff.conf /etc/nginx/kronflow.d/ && nginx -t -q && nginx -s reload")
        api = cleanup.enter_context(subprocess.Popen(
            ["docker", "run", "--rm", "--init", "-i", "--name", name + "-apis", "--network", network, "--read-only",
             "--tmpfs", "/tmp:rw,mode=1777", APIS, "python", "-B", "deploy/bootstrap/oidc-lab/bff_smoke.py"], **PIPE,
        ))
        config = {"issuer": ISSUER, "resources": RESOURCES, "clients": clients, "subject": person["sub"],
                  "organization": person["organization"], "emails": [email, SECOND], "cases": cases}
        if ask(api, json.dumps(config)) != '"READY"':
            raise RuntimeError("Lab services did not start")
        with subprocess.Popen(
            ["docker", "run", "--rm", "--init", "-i", "--network", network, CLIENT, "node", script + ".mjs"], **PIPE,
        ) as browser:
            public = pem[pem.index("-----BEGIN CERTIFICATE"):].split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n"
            browser.stdin.write(json.dumps(
                {"issuer": ISSUER, "email": email, "password": password, "second": SECOND, "certificate": public, "cases": cases}) + "\n")
            browser.stdin.flush()
            for line in browser.stdout:
                action = line.strip()
                if not action.startswith("@"):
                    print(action, flush=True)
                    continue
                if action == "@PROVIDER_DOWN":
                    docker("exec", name, "python", "-c", SERVE_DOWN)
                    answer = "null"
                elif action.startswith("@VERIFY "):
                    docker("exec", name, "python", "-c", VERIFY, action.split(" ")[1])
                    answer = "null"
                else:
                    answer = ask(api, action[1:])
                browser.stdin.write(answer + "\n")
                browser.stdin.flush()
        if browser.returncode:
            raise RuntimeError("Browser session check failed")
        ask(api, "LEAKS")
        logs = subprocess.run(["docker", "logs", name + "-app"], capture_output=True, text=True, check=True)
        assert "GET / " in logs.stdout + logs.stderr or "GET /login" in logs.stdout + logs.stderr
        assert "/bff/" not in logs.stdout + logs.stderr and "code=" not in logs.stdout + logs.stderr
        print("OK no token, code or personal data in Redis or in the logs", flush=True)
        api.stdin.close()
        if api.wait(timeout=60):
            raise RuntimeError("Lab services failed")
    print(f"OK lab removed after {time.monotonic() - started:.0f} s", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    main(sys.argv[1] if len(sys.argv) > 1 else "bff")
