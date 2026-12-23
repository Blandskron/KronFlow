"""Exercise a disposable Compose demo project."""

import argparse
import json
import os
import re
import secrets
import subprocess
import time
from http.cookiejar import CookieJar
from urllib.parse import unquote_plus, urlencode
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from gateway_smoke import check_gateway


def endpoint(variable, default):
    return f"http://localhost:{os.getenv(variable, default)}"


def check_database_roles(project, standard):
    """Each service connects with its own role and is refused in the other one's schemas."""
    compose = ["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project, "exec", "-T", "postgres"]

    def psql(role, statement):
        # The image trusts connections from inside its own container.
        login = 'psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -At -d "$(cat /run/kronflow/database)" -U "$1" -c "$2"'
        return subprocess.run(compose + ["sh", "-c", login, "sh", role, statement], capture_output=True, text=True, encoding="utf-8")

    auth, operational = "kronflow_auth_service", "kronflow_operational_service"
    sessions = psql(auth, "SELECT DISTINCT usename FROM pg_stat_activity WHERE client_addr IS NOT NULL AND client_addr <> '127.0.0.1'")
    assert set(sessions.stdout.split()) <= {auth, operational}, "A service still connects as another role"
    for role, allowed, refused in (
        (auth, "auth_.django_migrations", "operational.tenant_runtime"),
        (operational, "operational.tenant_runtime", "auth_.django_migrations"),
    ):
        assert psql(role, f"SELECT count(*) FROM {allowed}").returncode == 0, (role, allowed)
        denied = psql(role, f"SELECT count(*) FROM {refused}")
        assert denied.returncode and "permission denied" in denied.stderr, (role, refused)


def check_redis_users(project, standard):
    """Each service reaches its own keys only, and nobody enters without a password."""
    compose = ["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project, "exec", "-T", "redis"]

    assert "NOAUTH" in subprocess.run(compose + ["redis-cli", "get", "x"], capture_output=True, text=True, check=True).stdout
    owners = {
        "auth": (":1:smoke", "kronflow:jwt_revoked:smoke", "flowkron:jwt_revoked:smoke"),
        "operational": ("kronflow:ingest_rl:smoke",),
        "mail": ("email-gateway:smoke",),
        "bff": ("kronflow:bff:smoke",),
    }
    writes = ("set {} 1", "del {}", "zadd {} 1 a", "expire {} 1", "eval x 1 {}")
    expected = {}
    for user in ("auth", "operational", "agent", "mail"):
        for owner, keys in owners.items():
            for key in keys:
                expected[f"{user} get {key}"] = user == owner or ("jwt_revoked" in key and user in ("operational", "agent"))
                for command in writes:
                    if user != owner:
                        expected[f"{user} {command.format(key)}"] = False
        for command in ("flushall", "keys *", "scan 0", "config get x", "acl list"):
            expected[f"{user} {command}"] = False
    # The server evaluates each command as that user without running it.
    login = 'REDISCLI_AUTH="$(cat /run/kronflow/operator_password)" exec redis-cli --user operator'
    script = "".join(f"ACL DRYRUN {command}\n" for command in expected)
    answers = subprocess.run(compose + ["sh", "-c", login], input=script, capture_output=True, text=True, check=True).stdout.splitlines()
    assert [answer == "OK" for answer in answers] == list(expected.values()), dict(zip(expected, answers))


def check_service_pairs(project, standard):
    """The credential of each pair of services opens the routes of that pair and no other."""
    compose = ["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project, "exec", "-T"]

    def secret(service, name):
        return subprocess.run([*compose, service, "cat", f"/run/kronflow/{name}"], capture_output=True, text=True, check=True).stdout

    tokens = {
        "auth>operational": secret("auth", "operational_internal_token"),
        "auth>baileys": secret("auth", "baileys_internal_token"),
        "agent>operational": secret("agent", "internal_token"),
        "operational>agent": secret("operational", "agent_service_token"),
        "operational>baileys": secret("operational", "baileys_service_token"),
        "baileys>operational": secret("baileys", "internal_token"),
        "baileys>agent": secret("baileys", "agent_service_token"),
        **{f"operator>{service}": secret(service, "operator_token") for service in ("operational", "agent", "baileys")},
    }
    assert len(set(tokens.values())) == len(tokens), "Two pairs share a credential"
    turn = {"conversation_id": "1", "customer": {"external_id": "smoke"}, "message": {"type": "text", "content": "Hola", "attachments": []}}
    missing = 999999999  # No such workspace: an accepted call changes nothing.
    operational, agent, baileys = "http://operational:8001", "http://agent:8002", "http://baileys:3001/internal/baileys"
    routes = [
        (f"{operational}/internal/tenants/{missing}/lifecycle/session", "X-Internal-Token", None, ["auth>operational"]),
        (f"{operational}/internal/tenants/{missing}/runtime", "X-Internal-Token", None, ["auth>operational", "agent>operational"]),
        (f"{operational}/internal/tenants/{missing}/context/status", "X-Internal-Token", None, ["agent>operational"]),
        (f"{operational}/internal/metrics", "X-Internal-Token", None, ["operator>operational"]),
        (f"{operational}/api/v1/ingest/whatsapp/runtime-ready", "X-Baileys-Token", None, ["baileys>operational"]),
        (f"{agent}/api/v1/agent/internal/tenants/{missing}/messages", "X-Internal-Token", {**turn, "channel": "webchat"}, ["operational>agent"]),
        (f"{agent}/api/v1/agent/internal/whatsapp/{missing}", "X-Baileys-Token", {**turn, "channel": "whatsapp"}, ["baileys>agent"]),
        (f"{agent}/internal/metrics", "X-Internal-Token", None, ["operator>agent"]),
        (f"{baileys}/tenants/{missing}/session", "Authorization", None, ["auth>baileys", "operational>baileys"]),
        (f"{baileys}/tenants/{missing}/messages", "Authorization", {}, ["operational>baileys"]),
        (f"{baileys}/metrics", "Authorization", None, ["operator>baileys"]),
    ]
    probes, expected = [], []
    for url, header, payload, accepted in routes:
        for pair, token in tokens.items():
            value = f"Bearer {token}" if header == "Authorization" else token
            probes.append([url, {header: value, "X-KronFlow-Tenant": str(missing), "Content-Type": "application/json"}, payload])
            expected.append((url, pair, pair in accepted))
    # Baileys publishes no port, so the calls start inside the network. The credentials travel by stdin.
    script = """
import json, sys, urllib.error, urllib.request
for url, headers, payload in json.load(sys.stdin):
    data = None if payload is None else json.dumps(payload).encode()
    try:
        status = urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=15).status
    except urllib.error.HTTPError as error:
        status = error.code
    print(status)
"""
    run = subprocess.run([*compose, "operational", "python", "-c", script], input=json.dumps(probes), capture_output=True, text=True, check=True)
    statuses = [int(line) for line in run.stdout.split()]
    wrong = [(url, pair, status) for (url, pair, allowed), status in zip(expected, statuses) if (status not in (401, 403)) != allowed]
    assert len(statuses) == len(expected) and not wrong, wrong


def main(project, standard=False):
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    auth = endpoint("AUTH_PORT", "8000")
    operational = endpoint("OPERATIONAL_PORT", "8001")
    agent = endpoint("AGENT_CORE_PORT", "8002")
    landing = endpoint("LANDING_PORT", "8080")
    crm = endpoint("APP_PORT", "8081")

    def fetch(url, payload=None, headers=None, *, form=False):
        body = None
        if payload is not None:
            body = (urlencode(payload) if form else json.dumps(payload)).encode()
        content_type = "application/x-www-form-urlencoded" if form else "application/json"
        req = Request(
            url,
            data=body,
            headers={"Content-Type": content_type, **(headers or {})},
        )
        with opener.open(req, timeout=20) as response:
            if response.headers.get_content_type() != "application/json":
                return response.read().decode()
            data = json.load(response)
            return data.get("data", data)

    def expect_rejected(code, url, payload=None, headers=None):
        try:
            fetch(url, payload, headers)
        except HTTPError as error:
            assert error.code == code, (url, error.code)
        else:
            raise AssertionError(f"Expected HTTP {code} for {url}")

    assert "KronFlow" in fetch(landing)
    assert "KronFlow" in fetch(crm + "/login")
    assert fetch(operational + "/readyz")["status"] == "ready"
    assert fetch(agent + "/ready")["status"] == "ready"

    issuer = endpoint("KRONIAM_PORT", "8090")
    for probe in ("live", "ready"):
        fetch(f"{issuer}/health/{probe}")
    discovery = fetch(issuer + "/.well-known/openid-configuration")
    assert discovery["issuer"] == issuer and discovery["code_challenge_methods_supported"] == ["S256"]

    check_database_roles(project, standard)
    check_redis_users(project, standard)
    check_service_pairs(project, standard)

    if standard:
        compose = ["docker", "compose", "-p", project]
        check = "from django.contrib.auth import get_user_model; assert not get_user_model().objects.filter(is_superuser=True).exists()"
        subprocess.run(compose + ["exec", "-T", "auth", "python", "manage.py", "shell", "-c", check], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        email = f"smoke-{secrets.token_hex(5)}@example.com"
        password = f"Synthetic-{secrets.token_urlsafe(24)}"
        assert fetch(auth + "/api/v1/auth/signup/", {"email": email})["accepted"]
        # Console mail in this disposable instance only. Never print tokens or logs.
        mail = subprocess.check_output(compose + ["logs", "--no-color", "--tail", "80", "auth"], text=True, encoding="utf-8", errors="replace")
        match = re.search(r"/registrarse#token=([^\s]+)", mail)
        assert match, "No test verification mail was emitted"
        assert fetch(auth + "/api/v1/auth/signup/complete/", {"token": unquote_plus(match.group(1)), "password": password})["created"]
        session = fetch(auth + "/api/v1/auth/login/", {"email": email, "password": password})
        assert session["onboarding_required"]
        onboarded = fetch(auth + "/api/v1/tenants/onboarding/", {"name": "Synthetic Open Workspace"}, {"Authorization": f"Bearer {session['access']}"})
        headers = {"Authorization": f"Bearer {onboarded['access']}", "X-Tenant-ID": str(onboarded["tenant_id"])}
        assert "TENANT_OWNER" in onboarded["roles"]
        assert isinstance(fetch(operational + "/api/v1/leads", headers=headers), dict)
        check_gateway(compose, headers)
        print("Verified clean standard stack, no superuser, account verification, first workspace, access to its Operational data and the gateway.")
        return

    compose = ["docker", "compose", "-f", "compose.demo.yaml", "-p", project, "exec", "-T"]
    password = subprocess.check_output(
        compose
        + [
            "auth",
            "cat",
            "/run/kronflow/bootstrap_admin_password",
        ],
        text=True,
    ).strip()
    session = fetch(
        auth + "/api/v1/auth/login/",
        {"email": "admin@example.com", "password": password},
    )
    assert session["tenant_id"] and not session["subscription"]["requires_paid_plan"]
    headers = {
        "Authorization": f"Bearer {session['access']}",
        "X-Tenant-ID": str(session["tenant_id"]),
    }
    me = fetch(auth + "/api/v1/auth/me/", headers=headers)
    assert me["tenant"]["name"] == "BLANDSKRON"
    assert "TENANT_OWNER" in me["roles"] and "crm.manage" in me["permissions"]
    assert me["user"]["profile"]["email_verified_at"]

    django_login = auth + "/admin/login/"
    admin_login_form = fetch(django_login)
    csrf_match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', admin_login_form)
    assert csrf_match, "Django admin did not return a login form."
    fetch(
        django_login,
        {
            "username": "admin@example.com",
            "password": password,
            "csrfmiddlewaretoken": csrf_match.group(1),
            "next": "/admin/auth/user/",
        },
        {"Referer": django_login},
        form=True,
    )
    django_users = fetch(auth + "/admin/auth/user/")
    assert 'id="changelist"' in django_users and "admin@example.com" in django_users
    assert isinstance(fetch(operational + "/api/v1/leads", headers=headers), dict)
    whatsapp = fetch(f"{auth}/api/v1/tenants/{session['tenant_id']}/whatsapp/", headers=headers)
    assert whatsapp["status"] == "disconnected"
    documents = fetch(agent + "/api/v1/context/documents", headers=headers)
    assert "agente-demo-blandskron.txt" in json.dumps(documents)
    refresh_headers = {**headers, "Authorization": f"Bearer {session['refresh']}"}
    expect_rejected(401, operational + "/api/v1/leads", headers=refresh_headers)
    expect_rejected(401, agent + "/api/v1/context/documents", headers=refresh_headers)
    fetch(
        agent + "/api/v1/context/documents/upload",
        {
            "title": "Compose smoke test",
            "filename": "compose-smoke.md",
            "content": "La palabra de prueba del despliegue es orquidea.",
            "status": "active",
        },
        headers,
    )
    simulation = fetch(
        agent + "/api/v1/agent/simulate",
        {
            "channel": "webchat",
            "conversation_id": "compose-smoke",
            "customer": {"external_id": "synthetic"},
            "message": {"content": "¿Cuál es la palabra de prueba del despliegue?"},
        },
        headers,
    )
    assert simulation["sources"] and "orquidea" in simulation["reply"]["content"].lower()

    check_gateway(["docker", "compose", "-f", "compose.demo.yaml", "-p", project], headers)

    csrf = fetch(auth + "/api/v1/contact/csrf/", headers={"Origin": landing})
    contact = fetch(
        auth + "/api/v1/contact/messages/",
        {
            "name": "Persona de prueba",
            "email": "compose-test@example.com",
            "message": "Este mensaje comprueba el formulario de contacto.",
            "accept_terms": True,
        },
        {"Origin": landing, "X-CSRFToken": csrf["csrfToken"]},
    )
    assert contact["id"]
    tenant = f"{auth}/api/v1/tenants/{session['tenant_id']}"
    assert fetch(tenant + "/suspend/", {}, headers)["status"] == "suspended"
    # Suspension revokes every token already issued for the workspace, in all services.
    expect_rejected(401, auth + "/api/v1/auth/me/", headers=headers)
    expect_rejected(401, operational + "/api/v1/leads", headers=headers)
    expect_rejected(401, agent + "/api/v1/context/documents", headers=headers)
    time.sleep(1.1)  # revocation epochs cover tokens issued in the same second
    login = {"email": "admin@example.com", "password": password}
    suspended = fetch(auth + "/api/v1/auth/login/", login)
    assert suspended["tenant_id"] is None, "A suspended workspace must not be selected at sign in."
    headers["Authorization"] = f"Bearer {suspended['access']}"
    expect_rejected(401, operational + "/api/v1/leads", headers=headers)
    expect_rejected(401, agent + "/api/v1/context/documents", headers=headers)
    assert fetch(tenant + "/activate/", {}, headers)["status"] == "active"
    session = fetch(auth + "/api/v1/auth/login/", login)
    headers = {"Authorization": f"Bearer {session['access']}", "X-Tenant-ID": str(session["tenant_id"])}
    assert isinstance(fetch(operational + "/api/v1/leads", headers=headers), dict)
    fetch(agent + "/api/v1/context/documents", headers=headers)  # raises unless 2xx
    print("Verified landing, sign in, admin, tenant data, agent simulation, contact, refresh rejection, the gateway and workspace suspension/reactivation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("--standard", action="store_true", help="Exercise a clean, disposable standard Compose project.")
    args = parser.parse_args()
    main(args.project, args.standard)
