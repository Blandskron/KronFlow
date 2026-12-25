"""Exercise a disposable Compose demo project."""

import argparse
import json
import os
import subprocess
import time

from gateway_smoke import Gateway, check_gateway, check_session_backend
from identity_smoke import check_identity, check_sign_in
from network_smoke import check_networks
from person_smoke import Person

# Who administers KronIAM and, once this email is proved, KronFlow.
OWNER = os.getenv("KRONIAM_OWNER_EMAIL") or "admin@example.com"


def check_database_roles(project, standard):
    """The services connect with the role of Operational, which administers nothing."""
    compose = ["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project, "exec", "-T", "postgres"]

    def psql(role, statement):
        # The image trusts connections from inside its own container.
        login = 'psql -X -h 127.0.0.1 -v ON_ERROR_STOP=1 -At -d "$(cat /run/kronflow/database)" -U "$1" -c "$2"'
        return subprocess.run(compose + ["sh", "-c", login, "sh", role, statement], capture_output=True, text=True, encoding="utf-8")

    operational = "kronflow_operational_service"
    sessions = psql(operational, "SELECT DISTINCT usename FROM pg_stat_activity WHERE client_addr IS NOT NULL AND client_addr <> '127.0.0.1'")
    assert set(sessions.stdout.split()) <= {operational}, "A service still connects as another role"
    assert psql(operational, "SELECT count(*) FROM operational.tenant_runtime").returncode == 0
    for refused in ("CREATE ROLE forged", "ALTER ROLE CURRENT_USER SUPERUSER", "SELECT count(*) FROM pg_authid"):
        denied = psql(operational, refused)
        assert denied.returncode and "permission denied" in denied.stderr, refused


def check_redis_users(project, standard):
    """Each service reaches its own keys only, and nobody enters without a password."""
    compose = ["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project, "exec", "-T", "redis"]

    assert "NOAUTH" in subprocess.run(compose + ["redis-cli", "get", "x"], capture_output=True, text=True, check=True).stdout
    owners = {
        # Nobody writes them since Auth is gone.
        "": (":1:smoke", "kronflow:jwt_revoked:smoke", "flowkron:jwt_revoked:smoke"),
        "operational": ("kronflow:ingest_rl:smoke",),
        "mail": ("email-gateway:smoke",),
        "bff": ("kronflow:bff:smoke",),
    }
    writes = ("set {} 1", "del {}", "zadd {} 1 a", "expire {} 1", "eval x 1 {}")
    expected = {}
    for user in ("operational", "agent", "mail", "bff"):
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
        "agent>operational": secret("agent", "internal_token"),
        "operational>agent": secret("operational", "agent_service_token"),
        "operational>baileys": secret("operational", "baileys_service_token"),
        "baileys>operational": secret("baileys", "internal_token"),
        "mail>operational": secret("mail", "operational_internal_token"),
        "bff>operational": secret("bff", "bff_context_token"),
        "baileys>agent": secret("baileys", "agent_service_token"),
        **{f"operator>{service}": secret(service, "operator_token") for service in ("operational", "agent", "baileys")},
    }
    assert len(set(tokens.values())) == len(tokens), "Two pairs share a credential"
    turn = {"conversation_id": "1", "customer": {"external_id": "smoke"}, "message": {"type": "text", "content": "Hola", "attachments": []}}
    event = {"event_id": "smoke", "event_type": "bounced", "message_id": "smoke-unknown", "occurred_at": "2026-01-01T00:00:00Z"}
    person = {"issuer": "https://id.example.test", "subject": "smoke-unknown", "issued_at": time.time()}
    missing = 999999999  # No such workspace: an accepted call changes nothing.
    operational, agent, baileys = "http://operational:8001", "http://agent:8002", "http://baileys:3001/internal/baileys"
    routes = [
        (f"{operational}/internal/tenants/{missing}/lifecycle/session", "X-Internal-Token", None, []),
        (f"{operational}/internal/tenants/{missing}/runtime", "X-Internal-Token", None, ["agent>operational"]),
        (f"{operational}/internal/tenants/{missing}/context/status", "X-Internal-Token", None, ["agent>operational"]),
        (f"{operational}/internal/email-events", "X-Internal-Token", event, ["mail>operational"]),
        (f"{operational}/internal/identity/v1/session", "X-Internal-Token", person, ["bff>operational"]),
        (f"{operational}/internal/identity/v1/companies", "X-Internal-Token", {}, ["bff>operational"]),
        (f"{operational}/internal/identity/v1/auth", "X-Internal-Token", {"actor_id": missing}, ["agent>operational"]),
        (f"{operational}/api/v1/leads", "Authorization", None, []),
        (f"{agent}/api/v1/context/status", "Authorization", None, []),
        (f"{operational}/internal/metrics", "X-Internal-Token", None, ["operator>operational"]),
        (f"{operational}/api/v1/ingest/whatsapp/runtime-ready", "X-Baileys-Token", None, ["baileys>operational"]),
        (f"{agent}/api/v1/agent/internal/tenants/{missing}/messages", "X-Internal-Token", {**turn, "channel": "webchat"}, ["operational>agent"]),
        (f"{agent}/api/v1/agent/internal/whatsapp/{missing}", "X-Baileys-Token", {**turn, "channel": "whatsapp"}, ["baileys>agent"]),
        (f"{agent}/internal/metrics", "X-Internal-Token", None, ["operator>agent"]),
        (f"{baileys}/tenants/{missing}/session", "Authorization", None, ["operational>baileys"]),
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


def check_workspace(person, standard):
    """The CRM and the agent of a company that has just been created. In the demo it has synthetic data."""
    leads = person.json("/bff/api/operational/leads")
    assert bool(leads["items"]) != standard, "Only the demo creates data"
    assert person.json("/bff/api/operational/company/whatsapp")["status"] == "disconnected"
    documents = "/bff/api/agent/context/documents"
    assert ("agente-demo-blandskron.txt" in json.dumps(person.json(documents))) != standard
    person.json(documents + "/upload", "POST", {
        "title": "Compose smoke test", "filename": "compose-smoke.md", "status": "active",
        "content": "La palabra de prueba del despliegue es orquidea.",
    })
    simulation = person.json("/bff/api/agent/agent/simulate", "POST", {
        "channel": "webchat", "conversation_id": "compose-smoke", "customer": {"external_id": "synthetic"},
        "message": {"content": "¿Cuál es la palabra de prueba del despliegue?"},
    })
    assert simulation["sources"] and "orquidea" in simulation["reply"]["content"].lower()


def check_administration(person, tenant):
    """Who administers the installation suspends a company and gives it back, and nobody works in it meanwhile."""
    def order(action, **given):
        return person.json("/bff/platform/" + action, "POST", {"input": given})

    assert [item["id"] for item in order("companies")["items"]] == [tenant]
    assert order("messages")["items"], "The message of the public site is not there"
    assert order("status", tenant_id=tenant, status="suspended")["status"] == "suspended"
    assert person.session()["tenants"] == []
    for path in ("/bff/api/operational/leads", "/bff/api/agent/context/documents"):
        assert person.call(path, headers={"X-Tenant-ID": str(tenant)})[0].status == 403, path
    # Until the worker closes the connection of WhatsApp, the answer is to try again in a few seconds.
    deadline = time.monotonic() + 60
    while True:
        response, body = person.call("/bff/platform/status", "POST", {"input": {"tenant_id": tenant, "status": "active"}})
        if response.status != 409 or json.loads(body)["code"] != "COMPANY_BUSY":
            break
        assert time.monotonic() < deadline, "The suspension never finished"
        time.sleep(1)
    assert response.status == 200 and json.loads(body)["data"]["status"] == "active", (response.status, body[:300])
    deadline = time.monotonic() + 30
    while person.call("/bff/api/operational/leads", headers={"X-Tenant-ID": str(tenant)})[0].status != 200:
        assert time.monotonic() < deadline, "The company did not come back"
        time.sleep(0.5)
    assert {"company.status.changed", "company.created"} <= {item["event"] for item in order("audit")["items"]}


def main(project, standard=False):
    gateway = Gateway(["docker", "compose", *([] if standard else ["-f", "compose.demo.yaml"]), "-p", project])
    check_networks(project)
    check_database_roles(project, standard)
    check_redis_users(project, standard)
    check_service_pairs(project, standard)
    check_session_backend(gateway, check_sign_in)

    person = Person(gateway, OWNER)
    person.choose_password()
    person.verify_email()
    assert person.sign_in() == "/app/home"
    session = person.session()
    assert (session["tenants"], session["administrator"]) == ([], True)
    assert person.call("/bff/api/operational/leads")[0].status == 403, "There is no company yet"
    tenant = person.json("/bff/companies", "POST", {"name": "Synthetic Open Workspace"})["tenant"]["id"]
    response, body = person.call("/bff/api/operational/leads")
    assert response.status == 403 and b"SECOND_FACTOR_REQUIRED" in body, (response.status, body[:300])
    person.protect()
    assert person.sign_in("/bff/login?again=true") == "/app/home"
    assert person.session()["roles"] == ["TENANT_OWNER"]

    check_workspace(person, standard)
    check_gateway(gateway, person)
    check_identity(gateway, person)
    check_administration(person, tenant)
    check_networks(project)
    print(
        "Verified networks, database and Redis users, credentials between services, KronIAM and its session, a new company with a "
        "second factor, its CRM and agent, the gateway, KronIAM switched off and the administration of the installation."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("--standard", action="store_true", help="Exercise a clean, disposable standard Compose project.")
    args = parser.parse_args()
    main(args.project, args.standard)
