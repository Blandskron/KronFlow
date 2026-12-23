"""Disposable KronIAM integration. Uses only the published image CLI and public protocols."""

import base64
import json
import re
import secrets
import subprocess
import sys
import tomllib
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIENT = "kf-oidc-client:lab"
COMPOSE = HERE.parents[1] / "compose/kroniam.yml"
IMAGE = re.search(
    r"image: \$\{KRONIAM_IMAGE:-(blandskron/kroniam:[^}\s]+)\}",
    COMPOSE.read_text(),
).group(1)


def docker(*args, data=None):
    result = subprocess.run(
        ["docker", *args], input=data, stdout=subprocess.PIPE, timeout=90, check=False
    )
    if result.returncode:
        raise RuntimeError(f"Docker {args[0]} failed")
    return result.stdout.decode().strip()


def stop(name):
    subprocess.run(
        ["docker", "stop", "-t", "2", name],
        stdout=subprocess.DEVNULL,
        timeout=25,
        check=True,
    )


def register(provider):
    clients = {}
    for filename in ("kronflow.toml", "agent.toml"):
        manifest = (HERE / filename).read_bytes()
        config = tomllib.loads(manifest.decode())
        for client in config["clients"]:
            assert client["name"] in {"agent", "browser", "operational"}
            assert client["secret_file"] == client["name"] + ".secret"
        docker("exec", "-i", provider, "sh", "-c", "cat > /tmp/app.toml", data=manifest)
        command = ("exec", provider, "kroniam", "register-application", "/tmp/app.toml")
        docker(*command)
        output = docker(*command)
        for spec in config["clients"]:
            name = spec["name"]
            client_id = re.search(
                rf"Cliente {re.escape(name)}: client_id (\S+)", output
            )
            assert client_id
            # Only the new, per-run secrets generated in this provider's tmpfs.
            secret = docker("exec", provider, "cat", "/tmp/" + spec["secret_file"])
            clients[name] = {"secret": secret, "id": client_id.group(1)}
        if filename == "kronflow.toml":
            web = config["clients"][0]
            params = {
                "resource": config["resource"],
                "callback": web["redirect_uris"][0],
                "logout": web["post_logout_redirect_uris"][0],
            }
    return {**params, "clients": clients}


def remote(cfg, network=None, public_ca=None):
    """Use an already provisioned test issuer. No provider lifecycle commands."""
    options = ["--network", network] if network else []
    if public_ca:
        options.extend(
            [
                "-e",
                "LAB_CA=" + base64.b64encode(public_ca.encode()).decode(),
                CLIENT,
                "sh",
                "-ec",
                'echo "$LAB_CA" | base64 -d > /tmp/trust.crt; NODE_EXTRA_CA_CERTS=/tmp/trust.crt exec node client.mjs',
            ]
        )
    else:
        options.append(CLIENT)
    report = docker(
        "run",
        "--rm",
        "--init",
        "-i",
        *options,
        data=(json.dumps({**cfg, "rotate": False}) + "\n").encode(),
    )
    print(report, flush=True)


def exercise(tls):
    name = "kf21-" + secrets.token_hex(5)
    network = name + "-net"
    issuer = "https://id.example.test:8443" if tls else "http://localhost:8000"
    print("START", issuer, flush=True)
    with ExitStack() as cleanup:
        docker("network", "create", "--internal", network)
        cleanup.callback(docker, "network", "rm", network)
        docker(
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "--network",
            network,
            "--network-alias",
            "id.example.test",
            "--tmpfs",
            "/data:rw,mode=1777",
            "--tmpfs",
            "/tmp:rw,mode=1777",
            "-e",
            "KRONIAM_PUBLIC_URL=" + issuer,
            "-e",
            "KRONIAM_TRUSTED_PROXIES=127.0.0.1",
            "--entrypoint",
            "sleep",
            IMAGE,
            "900",
        )
        cleanup.callback(stop, name)
        docker("exec", name, "kroniam", "migrate")
        email = "owner@example.com"
        password = secrets.token_urlsafe(32)
        docker(
            "exec",
            "-i",
            name,
            "sh",
            "-c",
            "umask 077; cat > /tmp/owner",
            data=password.encode(),
        )
        docker(
            "exec",
            name,
            "kroniam",
            "create-owner",
            "--email",
            email,
            "--password-file",
            "/tmp/owner",
        )
        cfg = register(name)
        cfg.update(issuer=issuer, email=email, password=password, rotate=True)
        docker("exec", "-d", name, "kroniam", "serve")
        docker(
            "exec",
            name,
            "sh",
            "-c",
            """for i in $(seq 1 40); do
          python -c "import urllib.request as u;u.urlopen('http://localhost:8000/health/ready',timeout=2)" 2>/dev/null && exit 0
          sleep 1
        done; exit 1""",
        )
        namespace = "container:" + name
        options = [
            "--network",
            namespace,
            CLIENT,
            "node",
            "client.mjs",
            "--loopback",
            "--fixture",
        ]
        if tls:
            proxy = name + "-edge"
            docker(
                "run",
                "-d",
                "--rm",
                "--name",
                proxy,
                "--network",
                namespace,
                CLIENT,
                "node",
                "tls.mjs",
            )
            cleanup.callback(stop, proxy)
            pem = docker(
                "exec",
                proxy,
                "sh",
                "-c",
                "for i in $(seq 1 20); do if test -s /tmp/lab.crt; then cat /tmp/lab.crt; exit 0; fi; sleep 1; done; exit 1",
            )
            options = [
                "--network",
                network,
                "-e",
                "LAB_CA=" + base64.b64encode(pem.encode()).decode(),
                CLIENT,
                "sh",
                "-ec",
                'echo "$LAB_CA" | base64 -d > /tmp/trust.crt; NODE_EXTRA_CA_CERTS=/tmp/trust.crt exec node client.mjs --fixture',
            ]
        with subprocess.Popen(
            ["docker", "run", "--rm", "--init", "-i", *options],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf8",
        ) as proc:
            proc.stdin.write(json.dumps(cfg) + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                if line.strip() in {"ROTATE", "REPLACE"}:
                    options = ["--compromised"] if line.strip() == "REPLACE" else []
                    docker("exec", name, "kroniam", "keys", "rotate", *options)
                    proc.stdin.write("rotated\n")
                    proc.stdin.flush()
                elif line.strip() == "CONTRACT":
                    if tls:
                        print("START independent remote consumer", flush=True)
                        remote(cfg, network, pem)
                    proc.stdin.write("ready\n")
                    proc.stdin.flush()
                else:
                    print(line.strip(), flush=True)
            if proc.wait():
                raise RuntimeError("OIDC check failed")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    if sys.argv[1:] == ["remote"]:
        remote(json.load(sys.stdin))
        raise SystemExit(0)
    if sys.argv[1:] not in ([], ["local"], ["tls"]):
        raise SystemExit("run.py [local|tls|remote]")
    for mode in sys.argv[1:] or ["local", "tls"]:
        exercise(mode == "tls")
