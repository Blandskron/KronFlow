"""Runs inside the disposable image, on the provider's isolated network namespace."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import ExitStack
from glob import glob
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[3]
OP, AGENT = (ROOT / "backend" / name for name in ("operational", "agent"))
PORTS = {"operational": 18092, "agent": 18093}
PATHS = {"operational": "/api/v1/leads", "agent": "/api/v1/context/status"}
BINARIES = Path(sorted(glob("/usr/lib/postgresql/*/bin"))[-1])


def call(url, method="GET", headers=None, data=None):
    request = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        error.close()
        return error.code, None


# Credential of the BFF in this run. Only it can say how the person signed in.
SIGNER = {"key": ""}


def proof(token, level="2", key=None):
    at = int(time.time()) - 1
    message = f"kronflow-sign-in {hashlib.sha256(token.encode()).hexdigest()} {level} {at}"
    return f"{level} {at} {hmac.new((key or SIGNER['key']).encode(), message.encode(), hashlib.sha256).hexdigest()}"


def api(name, token, tenant=None, channel="kroniam", signed=None):
    headers = {"Authorization": f"Bearer {token}"}
    if channel:
        # What the session backend adds. Without it, no token is worth anything.
        headers["X-KronFlow-Identity"] = channel
        headers["X-KronFlow-Sign-In"] = proof(token) if signed is None else signed
    if tenant is not None:
        headers["X-Tenant-ID"] = str(tenant)
    return call(f"http://127.0.0.1:{PORTS[name]}{PATHS[name]}", headers=headers)[0]


def expect(label, actual, wanted):
    # Status codes only: tokens and response bodies never reach the output.
    assert actual == wanted, f"{label}: {actual} != {wanted}"


def both(label, wanted, tokens, tenant=None, channel=None):
    """The same token for both APIs, or the one that KronIAM issued for each."""
    for name in PORTS:
        token, sent = (tokens, channel) if isinstance(tokens, str) else (tokens[name], channel or "kroniam")
        expect(f"{label} {name}", api(name, token, tenant, sent), wanted)


def signal(action):
    print(action, flush=True)
    assert sys.stdin.readline().strip() == "done"


class Provider:
    def __init__(self, config):
        self.config = config
        self.tokens = {name: config["tokens"][name] for name in PORTS}
        self.revocable = {name: config["tokens"][name + "-revocable"] for name in PORTS}

    def post(self, name, path, **data):
        client = self.config["clients"][name]["web"]
        basic = base64.b64encode(f"{client['id']}:{client['secret']}".encode()).decode()
        return call(
            self.config["issuer"] + path, "POST",
            {"Authorization": "Basic " + basic, "Content-Type": "application/x-www-form-urlencoded"},
            urlencode(data).encode(),
        )

    def refresh(self, name, token):
        return self.post(
            name, "/oauth/token", grant_type="refresh_token",
            refresh_token=token["refresh"], resource=self.config["resources"][name],
        )

    def renew(self, sessions=None):
        for name, token in (sessions or self.tokens).items():
            status, body = self.refresh(name, token)
            expect("refresh " + name, status, 200)
            token.update(access=body["access_token"], refresh=body["refresh_token"])
        return self.access()

    def access(self):
        return {name: token["access"] for name, token in self.tokens.items()}


def start(cleanup, module, port, cwd, env, *options, log=subprocess.DEVNULL):
    process = subprocess.Popen(
        [sys.executable, "-B", "-m", "uvicorn", module, "--port", str(port), "--no-access-log", "--log-level", "error", *options],
        cwd=cwd, env={**os.environ, **env}, stdout=log, stderr=log,
    )
    cleanup.callback(process.wait)
    cleanup.callback(process.terminate)
    return process


def wait(url, method="GET"):
    for _ in range(100):
        try:
            if call(url, method)[0] < 500:
                return
        except OSError:
            pass
        time.sleep(0.2)
    raise AssertionError("service did not start")


def redis(work):
    process = subprocess.Popen(
        ["redis-server", "--port", "16379", "--save", "", "--bind", "127.0.0.1"], cwd=work, stdout=subprocess.DEVNULL
    )
    for _ in range(50):
        if subprocess.run(["redis-cli", "-p", "16379", "ping"], capture_output=True).stdout.strip() == b"PONG":
            return process
        time.sleep(0.1)
    raise AssertionError("redis did not start")


def prepare(config, work, cleanup, cases=()):
    """Operational and Agent with synthetic companies, each founded by somebody who is not in this run."""
    data = work / "pg"
    quiet = dict(check=True, stdout=subprocess.DEVNULL)
    subprocess.run([BINARIES / "initdb", "-D", data, "-A", "trust", "-U", "lab", "--no-locale", "-E", "UTF8"], **quiet)
    subprocess.run([BINARIES / "pg_ctl", "-D", data, "-l", work / "pg.log", "-o", f"-p 55431 -h 127.0.0.1 -k {work}", "-w", "start"], **quiet)
    cleanup.callback(subprocess.run, [BINARIES / "pg_ctl", "-D", data, "-m", "fast", "-w", "stop"], **quiet)
    subprocess.run(["createdb", "-h", "127.0.0.1", "-p", "55431", "-U", "lab", "product"], **quiet)
    cache = [redis(work)]
    cleanup.callback(lambda: (cache[0].terminate(), cache[0].wait()))

    agent_token, bff_token = secrets.token_urlsafe(), secrets.token_urlsafe()
    SIGNER["key"] = bff_token
    database = "postgresql+psycopg://lab@127.0.0.1:55431/product"

    def service(name, cwd, **env):
        client = config["clients"][name]["api"]
        start(cleanup, "app.main:app", PORTS[name], cwd, dict(
            REDIS_URL="redis://127.0.0.1:16379/0", JWT_REVOCATION_REQUIRED="true", EXTERNAL_IDENTITY_ENABLED="true",
            EXTERNAL_IDENTITY_ISSUER=config["issuer"], EXTERNAL_IDENTITY_ORGANIZATION=config["organization"],
            EXTERNAL_IDENTITY_INTROSPECTION_URL=config["issuer"] + "/oauth/introspect",
            EXTERNAL_IDENTITY_RESOURCE=config["resources"][name],
            EXTERNAL_IDENTITY_CLIENT_ID=client["id"], EXTERNAL_IDENTITY_CLIENT_SECRET=client["secret"], **env,
        ))

    service("operational", OP, AGENT_CALLER_TOKEN=agent_token, BFF_CALLER_TOKEN=bff_token, DATABASE_URL=database,
            APP_PUBLIC_URL="https://127.0.0.1:8802", INITIAL_ADMIN_EMAIL="owner@example.com")
    service("agent", AGENT, INTERNAL_TOKEN=agent_token, OPERATIONAL_SERVICE_URL=f"http://127.0.0.1:{PORTS['operational']}",
            CHAT_PROVIDER="local", DATABASE_URL=f"sqlite:///{work}/agent.db")
    wait("http://127.0.0.1:%d/readyz" % PORTS["operational"])
    wait("http://127.0.0.1:%d/ready" % PORTS["agent"])

    # The operator's side, with the code of the product.
    os.environ.update(DATABASE_URL=database)
    sys.path.insert(0, str(OP))
    from app.core.database import engine
    from app.services import admin_migrations, admin_snapshot, companies, company_store, identity_authority, team
    from sqlalchemy import select

    cleanup.callback(engine.dispose)
    admin_migrations.migrate(engine)

    def person(name, subject=None):
        return company_store.Person(config["issuer"], subject or "synthetic-" + name, time.time(), name + "@example.com", True, name)

    def found(name):
        form = SimpleNamespace(name=name, legal_name="", tax_id="", country="CL")
        founder = person("founder-" + name.lower().replace(" ", "-"))
        return companies.create_company(engine, founder, form)["tenant_id"]

    def hire(name, subject, tenant, role):
        """What accepting an invitation leaves: the person, known by their subject, with one role."""
        who = person(name, subject)
        with company_store.changing(engine, who.scope) as change:
            actor = company_store.ensure_actor(change, who)
            change.hold(f"t:{tenant}")
            seat, stamp = change.new_id(), company_store.now()
            change.add((admin_snapshot.memberships, {
                "id": seat, "tenant_id": tenant, "user_id": actor, "status": "active", "invited_by_id": None,
                "joined_at": stamp, "revoked_at": None, "created_at": stamp, "updated_at": stamp,
            }))
            team.set_roles(change, tenant, seat, [team.roles_of(change.conn, tenant)[role][0]])
        return SimpleNamespace(actor=actor, tenant=tenant, seat=seat)

    def move(actor, *states):
        """The operator blocks a person, or lets them in again with a new sign-in."""
        links = identity_authority.links
        for state in states:
            with admin_snapshot.bind(engine).connect() as conn:
                generation = conn.scalar(select(links.c.generation).where(links.c.actor_id == actor))
            identity_authority.transition(engine, actor, state, generation)

    return SimpleNamespace(
        engine=engine, cache=cache, bff_token=bff_token, rows=admin_snapshot, team=team, hire=hire, move=move,
        first=found("First"), foreign=found("Foreign"), cases={case: found("Case " + case) for case in cases},
    )


def exercise(config, work, cleanup):
    provider = Provider(config)
    lab = prepare(config, work, cleanup)
    tenant, access = lab.first, provider.access()
    both("nobody without a company", 403, access, tenant)
    seat = lab.hire("owner", provider.tokens["operational"]["sub"], tenant, "TENANT_OWNER")
    both("the owner", 200, access, tenant)
    for signed in ("", proof(access["operational"], "1"), proof(access["operational"], key="synthetic-other-key"), proof(access["agent"])):
        expect("owner without a proof of the second factor", api("operational", access["operational"], tenant, signed=signed), 403)
    print("OK a person enters by their subject, and no owner without a signed second factor", flush=True)

    both("token without its channel", 401, access["operational"], tenant)
    # Shaped as the ones that KronFlow issued by itself until KronIAM.
    own = ".".join(base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in (
        {"alg": "RS256", "typ": "JWT"}, {"iss": "kronflow-auth", "aud": "kronflow", "sub": str(seat.actor), "tenant_id": tenant}, "synthetic",
    ))
    both("token of KronFlow itself", 401, own, tenant)
    both("token of KronFlow itself in the channel of KronIAM", 401, own, tenant, channel="kroniam")
    both("unknown channel", 401, access, tenant, channel="auth")
    both("crossed audience", 401, {"operational": access["agent"], "agent": access["operational"]}, tenant)
    for kind in ("id_token", "refresh"):
        both(kind, 401, {name: value[kind] for name, value in provider.tokens.items()}, tenant)
    both("unknown opaque token", 401, "synthetic-unknown-access-token", tenant, channel="kroniam")
    both("foreign tenant", 403, access, lab.foreign)
    both("missing tenant", 403, access)
    print("OK only KronIAM, through its channel, for its audience and for the companies of the person", flush=True)

    signal("ROTATE")
    access = provider.renew()
    both("after key rotation", 200, access, tenant)
    provider.renew(provider.revocable)
    revoked = {name: token["access"] for name, token in provider.revocable.items()}
    both("before revocation", 200, revoked, tenant)
    for name, token in revoked.items():
        expect("revoke " + name, provider.post(name, "/oauth/revoke", token=token, token_type_hint="access_token")[0], 200)
    both("revoked token", 401, revoked, tenant)
    for name, token in provider.revocable.items():
        expect("refresh after revocation " + name, provider.refresh(name, token)[0], 400)
    both("other session", 200, access, tenant)
    print("OK key rotation, refresh and immediate revocation", flush=True)

    # Another owner changes them: nobody can leave a company without one.
    peer = lab.hire("peer", None, tenant, "TENANT_OWNER")

    def change(**values):
        lab.team.change_member(lab.engine, peer.actor, tenant, seat.seat, **values)

    change(role_codes=["VIEWER"])
    expect("viewer reads CRM", api("operational", access["operational"], tenant), 200)
    expect("viewer needs no second factor", api("operational", access["operational"], tenant, signed=""), 200)
    expect("viewer cannot manage agents", api("agent", access["agent"], tenant), 403)
    change(status="suspended")
    both("suspended membership", 403, access, tenant)
    change(status="active", role_codes=["TENANT_OWNER"])
    both("restored membership", 200, access, tenant)
    print("OK live roles and suspension from the product", flush=True)

    lab.cache[0].terminate()
    lab.cache[0].wait()
    both("Redis down", 200, access, tenant)
    lab.cache[0] = redis(work)
    lab.move(seat.actor, "blocked")
    both("blocked person", 403, access, tenant)
    lab.move(seat.actor, "external")
    both("token from before the block", 403, access, tenant)
    time.sleep(1.1)
    access = provider.renew()
    both("token from after the block", 200, access, tenant)
    print("OK Redis outage, and a block that no old token survives", flush=True)

    signal("PROVIDER_DOWN")
    both("provider down", 503, access, tenant)
    print("OK a provider outage denies every token", flush=True)


def main(run):
    if not __debug__ or not Path("/.dockerenv").exists():
        raise RuntimeError("Use the disposable container with assertions enabled")
    config = json.loads(sys.stdin.readline())
    path = f"{BINARIES}:{os.environ['PATH']}"
    os.environ.clear()
    os.environ.update(PATH=path, HOME="/tmp", PYTHONDONTWRITEBYTECODE="1")
    with TemporaryDirectory() as folder, ExitStack() as cleanup:
        run(config, Path(folder), cleanup)


if __name__ == "__main__":
    main(exercise)
