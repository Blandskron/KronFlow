"""Runs inside the disposable image, on the provider's isolated network namespace."""

import base64
import hashlib
import hmac
import json
import os
import runpy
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
AUTH, OP, AGENT = (ROOT / "backend" / name for name in ("auth", "operational", "agent"))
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
        # What the session backend adds. Without it, only Auth is asked.
        headers["X-KronFlow-Identity"] = channel
        headers["X-KronFlow-Sign-In"] = proof(token) if signed is None else signed
    if tenant is not None:
        headers["X-Tenant-ID"] = str(tenant)
    return call(f"http://127.0.0.1:{PORTS[name]}{PATHS[name]}", headers=headers)[0]


def expect(label, actual, wanted):
    # Status codes only: tokens and response bodies never reach the output.
    assert actual == wanted, f"{label}: {actual} != {wanted}"


def both(label, wanted, tokens, tenant=None, channel=None):
    """One token of Auth for both APIs, or the one that KronIAM issued for each."""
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


def prepare(config, work, cleanup, both_tenants=False, cases=()):
    """Auth, Operational, Agent and the administrative pilot with synthetic accounts."""
    data = work / "pg"
    quiet = dict(check=True, stdout=subprocess.DEVNULL)
    subprocess.run([BINARIES / "initdb", "-D", data, "-A", "trust", "-U", "pilot", "--no-locale", "-E", "UTF8"], **quiet)
    subprocess.run([BINARIES / "pg_ctl", "-D", data, "-l", work / "pg.log", "-o", f"-p 55431 -h 127.0.0.1 -k {work}", "-w", "start"], **quiet)
    cleanup.callback(subprocess.run, [BINARIES / "pg_ctl", "-D", data, "-m", "fast", "-w", "stop"], **quiet)
    for name in ("identity", "runtime"):
        subprocess.run(["createdb", "-h", "127.0.0.1", "-p", "55431", "-U", "pilot", name], **quiet)
    cache = [redis(work)]
    cleanup.callback(lambda: (cache[0].terminate(), cache[0].wait()))

    pilot_token, internal, agent_token, bff_token = (secrets.token_urlsafe() for _ in range(4))
    SIGNER["key"] = bff_token
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings.base", DJANGO_ALLOWED_HOSTS="testserver", DJANGO_DEBUG="True",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        JWT_PRIVATE_KEY_PATH=str(work / "private.pem"), JWT_PUBLIC_KEY_PATH=str(work / "public.pem"),
    )
    runpy.run_path(str(AUTH / "scripts/generate_jwt_keys.py"))
    # The same database, as in Compose: the administrative tables have their own schema.
    stage = "postgresql+psycopg://pilot@127.0.0.1:55431/runtime"
    start(cleanup, "app.admin_pilot:app", 18091, OP, dict(PRODUCT_ADMIN_DATABASE_URL=stage, ADMIN_PILOT_INTERNAL_TOKEN=pilot_token, ADMIN_PILOT_BFF_TOKEN=bff_token))
    common = dict(
        JWT_PUBLIC_KEY_PATH=str(work / "public.pem"), JWT_REVOCATION_REQUIRED="true",
        REDIS_URL="redis://127.0.0.1:16379/0", EXTERNAL_IDENTITY_ENABLED="true",
        EXTERNAL_IDENTITY_ISSUER=config["issuer"], EXTERNAL_IDENTITY_CONTEXT_URL="http://127.0.0.1:18091",
        EXTERNAL_IDENTITY_INTROSPECTION_URL=config["issuer"] + "/oauth/introspect",
        EXTERNAL_IDENTITY_CONTEXT_TOKEN=pilot_token, EXTERNAL_IDENTITY_ORGANIZATION=config["organization"],
    )

    def client(name):
        value = config["clients"][name]["api"]
        return dict(
            EXTERNAL_IDENTITY_RESOURCE=config["resources"][name],
            EXTERNAL_IDENTITY_CLIENT_ID=value["id"], EXTERNAL_IDENTITY_CLIENT_SECRET=value["secret"],
        )

    start(cleanup, "app.main:app", PORTS["operational"], OP, {
        **common, **client("operational"), "INTERNAL_TOKEN": internal, "AGENT_CALLER_TOKEN": agent_token,
        "BFF_CALLER_TOKEN": bff_token, "TENANT_LIFECYCLE_ENABLED": "true",
        "DATABASE_URL": stage,
    })
    start(cleanup, "app.main:app", PORTS["agent"], AGENT, {
        **common, **client("agent"), "INTERNAL_TOKEN": agent_token, "OPERATIONAL_SERVICE_URL": f"http://127.0.0.1:{PORTS['operational']}",
        "CHAT_PROVIDER": "local", "DATABASE_URL": f"sqlite:///{work}/agent.db",
    })

    sys.path[:0] = [str(AUTH), str(OP)]
    os.environ.update(
        DATABASE_URL="postgresql://pilot@127.0.0.1:55431/identity", REDIS_URL="redis://127.0.0.1:16379/0",
        TENANT_LIFECYCLE_ENABLED="true", OPERATIONAL_SERVICE_URL=f"http://127.0.0.1:{PORTS['operational']}",
        OPERATIONAL_INTERNAL_TOKEN=internal, ADMIN_PILOT_URL="http://127.0.0.1:18091",
        ADMIN_PILOT_INTERNAL_TOKEN=pilot_token, IDENTITY_AUTHORITY_ENFORCED="true",
    )
    import django

    django.setup()
    import logging

    logging.disable(logging.CRITICAL)
    from app.services import identity_authority as identity
    from app.services.admin_migrations import migrate
    from app.services.admin_snapshot import import_snapshot
    from apps.rbac.models import MembershipRole
    from apps.tenants.admin_export import export_admin
    from apps.tenants.models import TenantMembership
    from apps.tenants.services import create_owned_tenant, provision_operational_runtime
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.utils import timezone
    from rest_framework.test import APIClient
    from sqlalchemy import create_engine

    call_command("migrate", verbosity=0, interactive=False)
    password = secrets.token_urlsafe(24)

    def person(name):
        user = get_user_model().objects.create_user(username=name, email=f"{name}@example.com", password=password)
        user.profile.email_verified_at = timezone.now()
        user.profile.save()
        return user

    owner, colleague = person("owner"), person("colleague")
    tenant, first = create_owned_tenant(colleague, "First")
    foreign, _ = create_owned_tenant(colleague, "Foreign")
    member = TenantMembership.objects.create(tenant=tenant, user=owner, status="active")
    MembershipRole.objects.create(membership=member, role=tenant.roles.get(code="TENANT_OWNER"))
    wait("http://127.0.0.1:%d/readyz" % PORTS["operational"])
    wait("http://127.0.0.1:%d/ready" % PORTS["agent"])
    for item in (tenant, foreign):
        provision_operational_runtime(item)
    if both_tenants:
        second = TenantMembership.objects.create(tenant=foreign, user=owner, status="active")
        MembershipRole.objects.create(membership=second, role=foreign.roles.get(code="TENANT_OWNER"))
    team = {}
    for case in cases:
        # Each one in their own company, so that its plan or its suspension is only theirs.
        company, _ = create_owned_tenant(colleague, "Case " + case)
        provision_operational_runtime(company)
        worker = person(case)
        seat = TenantMembership.objects.create(tenant=company, user=worker, status="active")
        MembershipRole.objects.create(membership=seat, role=company.roles.get(code="VENDEDOR"))
        team[case] = SimpleNamespace(actor=worker.pk, tenant=company.pk, seat=seat.pk, viewer=company.roles.get(code="VIEWER").pk)
    export_admin(work / "admin.json")
    engine = create_engine(stage)
    cleanup.callback(engine.dispose)
    migrate(engine)
    import_snapshot(engine, (work / "admin.json").read_bytes())
    wait("http://127.0.0.1:18091/internal/admin/v1/status", "POST")
    for action in ("arm", "freeze", "sync", "activate"):
        with open(os.devnull, "w") as sink:
            call_command("admin_writer", action, stdout=sink)
    return SimpleNamespace(
        APIClient=APIClient, identity=identity, engine=engine, cache=cache, password=password, bff_token=bff_token,
        owner=owner, colleague=colleague, tenant=tenant, foreign=foreign, member=member, team=team,
    )


def exercise(config, work, cleanup):
    provider = Provider(config)
    lab = prepare(config, work, cleanup)
    APIClient, identity, cache, password = lab.APIClient, lab.identity, lab.cache, lab.password
    owner, colleague, tenant, foreign, member = lab.owner, lab.colleague, lab.tenant, lab.foreign, lab.member

    def login(user):
        response = APIClient().post(
            "/api/v1/auth/login/", {"email": user.email, "password": password, "tenant_id": tenant.pk}, format="json"
        )
        return response.status_code, (response.data.get("data") if response.status_code == 200 else None)

    def me(token):
        return APIClient().get("/api/v1/auth/me/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code

    # Auth is the only authority until a link is activated.
    (_, session), (_, peer) = login(owner), login(colleague)
    both("legacy before link", 200, session["access"])
    both("external without link", 403, provider.access(), tenant.pk)
    actor, subject = owner.pk, provider.tokens["operational"]["sub"]
    identity.transition(lab.engine, actor, "linking", 0, config["issuer"], subject)
    both("legacy while linking", 200, session["access"])
    both("external while linking", 403, provider.access(), tenant.pk)
    print("OK Auth is the only authority before the cut", flush=True)

    identity.transition(lab.engine, actor, "external", 1)
    both("token issued before the cut", 403, provider.access(), tenant.pk)
    time.sleep(1.1)
    access = provider.renew()
    both("external", 200, access, tenant.pk)
    for signed in ("", proof(access["operational"], "1"), proof(access["operational"], key="synthetic-other-key"), proof(access["agent"])):
        expect("owner without a proof of the second factor", api("operational", access["operational"], tenant.pk, signed=signed), 403)
    both("KronIAM token without its channel", 401, access["operational"], tenant.pk)
    both("Auth token in the channel of KronIAM", 401, peer["access"], tenant.pk, channel="kroniam")
    both("unknown channel", 401, access, tenant.pk, channel="auth")
    both("legacy after the cut", 401, session["access"])
    expect("Auth access after the cut", me(session["access"]), 401)
    expect("Auth login after the cut", login(owner)[0], 403)
    refreshed = APIClient().post("/api/v1/auth/refresh/", {"refresh": session["refresh"]}, format="json")
    expect("Auth refresh after the cut", refreshed.status_code, 401)
    both("other person keeps Auth", 200, peer["access"])
    print("OK one authority per actor, and no owner without a signed second factor", flush=True)

    both("crossed audience", 401, {"operational": access["agent"], "agent": access["operational"]}, tenant.pk)
    for kind in ("id_token", "refresh"):
        both(kind, 401, {name: value[kind] for name, value in provider.tokens.items()}, tenant.pk)
    header, body, signature = peer["access"].split(".")
    both("invalid signature", 401, ".".join((header, body, signature[::-1])))
    both("unknown opaque token", 401, "synthetic-unknown-access-token", tenant.pk, channel="kroniam")
    both("foreign tenant", 403, access, foreign.pk)
    both("missing tenant", 403, access)
    print("OK crossed audience, ID and refresh tokens, signature and foreign tenant", flush=True)

    signal("ROTATE")
    access = provider.renew()
    both("after key rotation", 200, access, tenant.pk)
    provider.renew(provider.revocable)
    revoked = {name: token["access"] for name, token in provider.revocable.items()}
    both("before revocation", 200, revoked, tenant.pk)
    for name, token in revoked.items():
        expect("revoke " + name, provider.post(name, "/oauth/revoke", token=token, token_type_hint="access_token")[0], 200)
    both("revoked token", 401, revoked, tenant.pk)
    for name, token in provider.revocable.items():
        expect("refresh after revocation " + name, provider.refresh(name, token)[0], 400)
    both("other session", 200, access, tenant.pk)
    print("OK key rotation, refresh and immediate revocation", flush=True)

    admin = APIClient()
    admin.credentials(HTTP_AUTHORIZATION="Bearer " + peer["access"])
    route = f"/api/v1/tenants/{tenant.pk}/members/{member.pk}/"
    expect("role change", admin.patch(route, {"role_codes": ["VIEWER"]}, format="json").status_code, 200)
    expect("viewer reads CRM", api("operational", access["operational"], tenant.pk), 200)
    expect("viewer needs no second factor", api("operational", access["operational"], tenant.pk, signed=""), 200)
    expect("viewer cannot manage agents", api("agent", access["agent"], tenant.pk), 403)
    expect("suspension", admin.patch(route, {"status": "suspended"}, format="json").status_code, 200)
    both("suspended membership", 403, access, tenant.pk)
    restored = admin.patch(route, {"status": "active", "role_codes": ["TENANT_OWNER"]}, format="json")
    expect("restored membership", restored.status_code, 200)
    both("restored membership", 200, access, tenant.pk)
    print("OK live roles and suspension from the product", flush=True)

    cache[0].terminate()
    cache[0].wait()
    both("Redis down, Auth token", 401, peer["access"])
    both("Redis down, external token", 200, access, tenant.pk)
    cache[0] = redis(work)
    both("Redis back", 200, peer["access"])

    # Rollback R: block, then return to Auth with a new sign-in.
    identity.transition(lab.engine, actor, "blocked", 2)
    both("blocked external", 403, access, tenant.pk)
    both("blocked legacy", 401, session["access"])
    expect("blocked login", login(owner)[0], 403)
    identity.transition(lab.engine, actor, "legacy", 3)
    both("old session stays closed", 401, session["access"])
    both("external after rollback", 403, provider.renew(), tenant.pk)
    time.sleep(1.1)
    status, session = login(owner)
    expect("new sign-in", status, 200)
    both("Auth after rollback", 200, session["access"])
    print("OK Redis outage and rollback without reviving sessions", flush=True)

    signal("PROVIDER_DOWN")
    both("provider down", 503, access, tenant.pk)
    both("provider down, Auth token", 200, session["access"])
    print("OK provider outage denies external tokens and keeps Auth working", flush=True)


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
