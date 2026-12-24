"""Task 22 lab: real KronIAM tokens against Auth, Operational and Agent. Synthetic data only."""

import base64
import io
import json
import secrets
import subprocess
import tarfile
import time
from contextlib import ExitStack
from pathlib import Path

from run import CLIENT, IMAGE, docker, stop

ROOT = Path(__file__).resolve().parents[3]
APIS = "kf-identity-apis:lab"
ISSUER = "http://localhost:8000"
RESOURCES = {
    "operational": "https://operational.example.test",
    "agent": "https://agent.example.test",
}
MANIFEST = """code = "kf-{name}"
name = "KronFlow {name}"
resource = "{resource}"

[[clients]]
name = "web"
kind = "web"
redirect_uris = ["http://localhost:8801/callback", "https://127.0.0.1:8802/bff/callback"]
post_logout_redirect_uris = ["https://127.0.0.1:8802/login"]
secret_file = "{name}-web.secret"

[[clients]]
name = "api"
kind = "api"
secret_file = "{name}-api.secret"
"""
SERVE_DOWN = """
import os, pathlib, signal
for entry in pathlib.Path('/proc').iterdir():
    if entry.name.isdigit() and int(entry.name) not in (1, os.getpid()):
        try: os.kill(int(entry.name), signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
"""


def build():
    names = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z", "backend/auth", "backend/operational",
         "backend/agent", "backend/bff", "deploy/bootstrap"],
        cwd=ROOT, stdout=subprocess.PIPE, check=True,
    ).stdout.decode().split("\0")
    context = io.BytesIO()
    with tarfile.open(fileobj=context, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        archive.add(Path(__file__).with_name("apis.Dockerfile"), "Dockerfile")
        for name in filter(None, names):
            if (ROOT / name).is_file():
                archive.add(ROOT / name, name)
    subprocess.run(
        ["docker", "build", "-q", "-t", APIS, "-"],
        input=context.getvalue(), stdout=subprocess.DEVNULL, check=True,
    )


def register(provider, name):
    manifest = MANIFEST.format(name=name, resource=RESOURCES[name]).encode()
    docker("exec", "-i", provider, "sh", "-c", "cat > /tmp/app.toml", data=manifest)
    output = docker("exec", provider, "kroniam", "register-application", "/tmp/app.toml")
    clients = {}
    for line in output.splitlines():
        for kind in ("web", "api"):
            if f"Cliente {kind}: client_id " in line:
                clients[kind] = {
                    "id": line.split("client_id ")[1].split()[0],
                    "secret": docker("exec", provider, "cat", f"/tmp/{name}-{kind}.secret"),
                }
    assert set(clients) == {"web", "api"}
    return clients


def provide(cleanup, name):
    """Start a disposable issuer with both applications and one synthetic person."""
    docker("network", "create", "--internal", name + "-net")
    cleanup.callback(docker, "network", "rm", name + "-net")
    docker(
        "run", "--rm", "-d", "--name", name, "--network", name + "-net",
        "--tmpfs", "/data:rw,mode=1777", "--tmpfs", "/tmp:rw,mode=1777",
        "-e", "KRONIAM_PUBLIC_URL=" + ISSUER, "--entrypoint", "sleep", IMAGE, "600",
    )
    cleanup.callback(stop, name)
    docker("exec", name, "kroniam", "migrate")
    email, password = "owner@example.com", secrets.token_urlsafe(32)
    docker("exec", "-i", name, "sh", "-c", "umask 077; cat > /tmp/owner", data=password.encode())
    docker("exec", name, "kroniam", "create-owner", "--email", email, "--password-file", "/tmp/owner")
    clients = {key: register(name, key) for key in RESOURCES}
    docker("exec", "-d", name, "kroniam", "serve")
    docker("exec", name, "python", "-c", f"""
import time, urllib.request as u
for _ in range(80):
    try: u.urlopen('{ISSUER}/health/ready', timeout=2); break
    except OSError: time.sleep(.5)
else: raise SystemExit(1)
""")
    return email, password, clients


def claims(token):
    """What an ID token of this run says. The console shows the same identifiers to an operator."""
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def sign_in(name, email, password, clients, suffixes=("",)):
    request = {
        "issuer": ISSUER, "email": email, "password": password,
        "applications": {
            key + suffix: {**clients[key]["web"], "resource": RESOURCES[key]}
            for key in RESOURCES for suffix in suffixes
        },
    }
    return json.loads(docker(
        "run", "--rm", "--init", "-i", "--network", "container:" + name, CLIENT, "node", "tokens.mjs",
        data=json.dumps(request).encode(),
    ))


def main():
    build()
    name = "kf22-" + secrets.token_hex(5)
    started = time.monotonic()
    with ExitStack() as cleanup:
        email, password, clients = provide(cleanup, name)
        network = "container:" + name
        # One session per application for the whole run and another one to revoke.
        tokens = sign_in(name, email, password, clients, ("", "-revocable"))
        print("OK KronIAM issued two sessions per application through Chromium", flush=True)
        organization = claims(tokens["operational"]["id_token"])["organization"]
        payload = {"issuer": ISSUER, "organization": organization, "resources": RESOURCES, "clients": clients, "tokens": tokens}
        with subprocess.Popen(
            ["docker", "run", "--rm", "--init", "-i", "--name", name + "-apis", "--network", network,
             "--read-only", "--tmpfs", "/tmp:rw,mode=1777", APIS],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8",
        ) as process:
            process.stdin.write(json.dumps(payload) + "\n")
            process.stdin.flush()
            for line in process.stdout:
                action = line.strip()
                if action == "ROTATE":
                    docker("exec", name, "kroniam", "keys", "rotate", "--compromised")
                elif action == "PROVIDER_DOWN":
                    docker("exec", name, "python", "-c", SERVE_DOWN)
                else:
                    print(action, flush=True)
                    continue
                process.stdin.write("done\n")
                process.stdin.flush()
        if process.returncode:
            raise RuntimeError("Identity profile check failed")
    print(f"OK lab removed after {time.monotonic() - started:.0f} s", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    main()
