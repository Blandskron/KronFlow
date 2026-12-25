"""KronIAM in a disposable Compose project: its profile, its two addresses and the clients. Called by smoke.py."""

import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

from gateway_smoke import API, CRM, IDENTITY

BROWSER = ("authorization_endpoint", "end_session_endpoint")
SERVER = ("token_endpoint", "jwks_uri", "revocation_endpoint", "introspection_endpoint")
FORGED = "203.0.113.9"
# In each API: the profile is on, with the organization of KronIAM, and its own client is the one KronIAM knows.
PROFILE = """
import base64, json, urllib.request
from app.core import external_identity as profile
from app.core.config import Settings
settings = Settings()
assert settings.external_identity_enabled and settings.jwt_revocation_required
def ask(secret):
    pair = base64.b64encode(f"{settings.external_identity_client_id}:{secret}".encode()).decode()
    headers = {"Authorization": "Basic " + pair, "Content-Type": "application/x-www-form-urlencoded"}
    return profile._post(settings.external_identity_introspection_url, b"token=synthetic-unknown-token", headers)
assert ask(settings.external_identity_client_secret.get_secret_value()) == (200, {"active": False})
assert ask("another-secret-of-the-same-length-or-so")[0] == 401
with urllib.request.urlopen("http://kroniam:8000/.well-known/openid-configuration", timeout=10) as response:
    print(json.dumps([settings.external_identity_issuer, settings.external_identity_resource, json.load(response), settings.external_identity_organization]))
"""


def check_addresses(gateway):
    """Browser and services see the same issuer. Only the calls between servers use the private address."""
    issuer = gateway.origin(IDENTITY)
    for probe in ("live", "ready"):
        gateway.wait(IDENTITY, f"/health/{probe}")
    public = json.loads(gateway.wait(IDENTITY, "/.well-known/openid-configuration"))
    assert public["issuer"] == issuer and public["code_challenge_methods_supported"] == ["S256"]
    assert all(public[name].startswith(issuer + "/") for name in (*BROWSER, *SERVER)), public
    with ThreadPoolExecutor(2) as pool:
        found = [json.loads(text) for text in pool.map(
            lambda api: gateway.docker("exec", "-T", api, "python", "-c", PROFILE), ("operational", "agent")
        )]
    assert found[0][1] != found[1][1], "Both APIs have the same audience"
    own = gateway.docker("exec", "-T", "bff", "cat", "/run/kronflow/bff_organization")
    assert {organization for *_, organization in found} == {own} and len(own) == 36, "Not the same organization"
    for configured, _, private, _ in found:
        assert configured == private["issuer"] == issuer, private["issuer"]
        assert all(private[name].startswith(issuer + "/") for name in BROWSER), private
        assert all(private[name].startswith("http://kroniam:8000/") for name in SERVER), private


def check_client_address(gateway):
    """The limits of KronIAM count each person, and nobody chooses the address that it sees."""
    gateway.request(IDENTITY, "/health/live", headers={"X-Forwarded-For": FORGED})
    # From the network of the services, without the gateway.
    direct = (
        "import urllib.request as u; "
        f"u.urlopen(u.Request('http://kroniam:8000/.well-known/openid-configuration', headers={{'X-Forwarded-For': '{FORGED}'}})).read()"
    )
    gateway.docker("exec", "-T", "agent", "python", "-c", direct)
    own = set(re.findall(r"inet ([\d.]+)", gateway.docker("exec", "-T", "gateway", "ip", "-o", "-4", "addr")))
    lines = [json.loads(line) for line in gateway.docker("logs", "--no-log-prefix", "--no-color", "kroniam").splitlines() if line.startswith("{")]
    clients = {line["client"] for line in lines if line.get("client") and line.get("route") != "health/ready"}
    assert clients and FORGED not in clients and not clients & (own - {"127.0.0.1"}), clients


def check_profile(gateway):
    """Production refuses plain HTTP and SQLite, and a second registration changes nothing."""
    run = ("run", "--rm", "--no-deps", "-T")

    def refused(setting):
        command = [*gateway.compose, *run, "-e", setting, "--entrypoint", "kroniam", "kroniam", "serve"]
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return done.returncode != 0 and "El perfil production exige" in done.stdout + done.stderr

    with ThreadPoolExecutor(3) as pool:
        settings = ("KRONIAM_PUBLIC_URL=http://localhost:8000", "KRONIAM_DATABASE_URL_FILE=")
        attempts = [pool.submit(refused, setting) for setting in settings]
        again = pool.submit(gateway.docker, *run, "kroniam-init")
        assert all(attempt.result() for attempt in attempts)
        assert again.result().count("Sin cambios.") == 2, "The registration is not repeatable"
    # The role of KronIAM owns one database, in its own server.
    login = "psql -X -h 127.0.0.1 -U kroniam -d {} -Atc 'SELECT rolsuper OR rolcreaterole OR rolcreatedb FROM pg_roles WHERE rolname = current_user'"
    assert gateway.docker("exec", "-T", "kroniam-postgres", "sh", "-c", login.format("kroniam")).strip() == "f"
    denied = subprocess.run(
        [*gateway.compose, "exec", "-T", "kroniam-postgres", "sh", "-c", login.format("postgres")], capture_output=True, text=True, encoding="utf-8"
    )
    assert denied.returncode and "permission denied" in denied.stderr


def check_sign_in(gateway, location):
    """`location` is where the BFF sends the browser. KronIAM accepts that return address and no other."""
    url = urlsplit(location)
    query = {name: values[0] for name, values in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}" == gateway.origin(IDENTITY)
    assert query["redirect_uri"] == gateway.origin(CRM) + "/bff/callback"

    def authorize(**changes):
        return gateway.request(IDENTITY, f"{url.path}?{urlencode({**query, **changes})}")[0]

    accepted = authorize()
    assert accepted.status in (302, 303) and "error=" not in accepted.headers["Location"], (accepted.status, accepted.headers["Location"])
    for altered in (query["redirect_uri"] + "/", query["redirect_uri"] + "?a=b", "https://crm.example.test/bff/callback"):
        response = authorize(redirect_uri=altered)
        assert response.status == 400 and not response.headers["Location"], (altered, response.status)


def check_without_kroniam(gateway, person, key):
    """While it is off nobody reads data with a session, but none is closed and the channels keep working."""
    services = ("kroniam", "kroniam-maintenance", "kroniam-postgres")
    gateway.docker("stop", *services)
    try:
        assert gateway.request(IDENTITY, "/health/live")[0].status in (502, 504)
        assert gateway.request(CRM, "/login")[0].status == 200
        assert person.session()["user"]["email"] == person.email
        for path in ("/bff/api/operational/leads", "/bff/api/agent/context/documents"):
            assert person.call(path)[0].status == 503, path
        lead, sent = {"name": "Synthetic", "email": "channel@example.com"}, {"X-KronFlow-Key": key, "Idempotency-Key": "smoke-without-kroniam"}
        response, body = gateway.request(API, "/api/v1/integrations/leads", "POST", lead, sent)
        assert response.status < 300, (response.status, body[:300])
        # Restarting them does not wait for KronIAM either.
        gateway.docker("up", "-d", "--wait", "--no-deps", "--force-recreate", "agent", "bff")
        gateway.wait(CRM, "/bff/health")
    finally:
        gateway.docker("start", *reversed(services))
    gateway.wait(IDENTITY, "/health/ready")
    # The same session, with nothing to do.
    assert isinstance(person.json("/bff/api/operational/leads"), dict)
    person.json("/bff/api/agent/context/documents")


def check_identity(gateway, person):
    check_addresses(gateway)
    check_client_address(gateway)
    check_profile(gateway)
    key = person.json("/bff/api/operational/integrations/credentials", "POST", {"name": "Leads", "scopes": ["leads:create"]})["api_key"]
    check_without_kroniam(gateway, person, key)
