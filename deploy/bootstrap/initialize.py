import base64
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlsplit
from uuid import UUID


def write(path: Path, value: str) -> str:
    if path.is_file() and path.read_text(encoding="utf-8") == value:
        return value
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(value.encode())
        temporary_path = Path(temporary.name)
    temporary_path.chmod(0o444)
    temporary_path.replace(path)
    return value


def credential(path: Path, variable: str = "") -> str:
    value = os.environ.get(variable) if variable else None
    if not value:
        value = path.read_text(encoding="utf-8") if path.is_file() else secrets.token_urlsafe(36)
    return write(path, value)


# Defaults used by volumes bootstrapped before the KronFlow rename (flowkron_*).
LEGACY_POSTGRES_USER = "flowkron_admin"
LEGACY_POSTGRES_DB = "flowkron_auth"
POSTGRES_USER = "kronflow_admin"
POSTGRES_DB = "kronflow_auth"


def identity(path: Path, variable: str, default: str, legacy: str, legacy_volume: bool) -> str:
    """Persist the cluster role/database once so renaming defaults never orphans a volume."""
    explicit = os.environ.get(variable)
    if explicit:
        return write(path, explicit)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return write(path, legacy if legacy_volume else default)


# What each service may do in Redis: only its own prefixes and only the commands its code uses.
# "%R~" is read only.
TRANSACTION = "+multi +exec +discard"
REVOCATIONS = ("kronflow:jwt_revoked:*", "flowkron:jwt_revoked:*")
READ_REVOCATIONS = " ".join(f"%R~{pattern}" for pattern in REVOCATIONS)
REDIS_RULES = {
    # :1:* is Django's cache: throttling, single-use codes and sign-in nonces.
    "auth": f"~:1:* ~{REVOCATIONS[0]} ~{REVOCATIONS[1]} +get +mget +set +mset +del +unlink +exists "
    f"+expire +persist +ttl +pttl +incrby +decrby {TRANSACTION}",
    "operational": f"~kronflow:ingest_rl:* {READ_REVOCATIONS} +get +mget +zadd +zcard +zremrangebyscore +expire {TRANSACTION}",
    "agent": f"{READ_REVOCATIONS} +get +mget",
    "mail": "~email-gateway:* +get +set +del +eval",
    # Browser sessions, encrypted with a key that only this service has.
    "bff": f"~kronflow:bff:* +get +getdel +set +del +exists +expire +hset +hgetall +sadd +srem +smembers +eval {TRANSACTION}",
}
CONNECTION = "+ping +hello +auth +select +echo +quit +client|setinfo +client|setname +client|id"
BUNDLED_REDIS = {"redis", "kronflow-redis", "flowkron-redis"}


def external_redis(variable: str) -> str:
    """The operator's own Redis. .env.example used to set the bundled one without a password: ignore that."""
    value = os.environ.get(variable, "").strip()
    url = urlsplit(value)
    return "" if url.hostname in BUNDLED_REDIS and not url.password else value


def initialize_redis(root: Path):
    redis = root / "redis"

    def user(name: str, rules: str) -> str:
        password = credential(redis / f"{name}_password")
        return f"user {name} on #{hashlib.sha256(password.encode()).hexdigest()} {rules}"

    lines = ["user default off", user("operator", "~* &* +@all")]
    lines += [user(name, f"{CONNECTION} {rules}") for name, rules in REDIS_RULES.items()]
    write(redis / "users.acl", "\n".join(lines) + "\n")

    def url(name: str, database: int) -> str:
        password = (redis / f"{name}_password").read_text(encoding="utf-8")
        return f"redis://{name}:{quote(password, safe='')}@redis:6379/{database}"

    external = external_redis("REDIS_URL")
    revocations = external_redis("JWT_REVOCATION_REDIS_URL") or external
    write(root / "iam/redis_url", external or url("auth", 0))
    write(root / "operational/redis_url", external or url("operational", 2))
    # Revocation markers live where auth writes them.
    write(root / "operational/jwt_revocation_redis_url", revocations or url("operational", 0))
    write(root / "agent/redis_url", revocations or url("agent", 0))
    write(root / "mail/redis_url", url("mail", 1))
    write(root / "bff/bff_redis_url", url("bff", 3))


# (who calls, who answers): the file the caller sends, the file the receiver accepts and the
# operator's variable. The first two keep the files and values that used to be shared.
PAIRS = {
    ("auth", "operational"): ("iam/operational_internal_token", "operational/internal_token", "OPERATIONAL_INTERNAL_TOKEN"),
    ("baileys", "operational"): ("channel/internal_token", "operational/baileys_internal_token", "BAILEYS_INTERNAL_TOKEN"),
    ("agent", "operational"): ("agent/internal_token", "operational/agent_caller_token", ""),
    ("operational", "agent"): ("operational/agent_service_token", "agent/operational_caller_token", ""),
    ("baileys", "agent"): ("channel/agent_service_token", "agent/baileys_internal_token", ""),
    ("auth", "baileys"): ("iam/baileys_internal_token", "channel/auth_caller_token", ""),
    ("mail", "operational"): ("mail/operational_internal_token", "operational/mail_caller_token", ""),
    ("bff", "operational"): ("bff/bff_context_token", "operational/bff_caller_token", ""),
    ("operational", "baileys"): ("operational/baileys_service_token", "channel/operational_caller_token", ""),
}


def initialize_pairs(root: Path):
    used = set()
    for sent, accepted, variable in PAIRS.values():
        sent, accepted = root / sent, root / accepted
        if not variable and sent.is_file() and sent.read_text(encoding="utf-8") in used:
            sent.unlink()  # Shared by the version before the pairs, or by a rollback to it.
        value = credential(sent, variable)
        # After a rotation the previous one is still accepted, until it is retired.
        previous = accepted.read_text(encoding="utf-8").split() if accepted.is_file() else []
        write(accepted, "\n".join([value, *(old for old in previous if old != value and old not in used)]))
        used.add(value)
    # Metrics and maintenance routes. Each service has its own; no other service receives it.
    for service in ("operational", "agent", "channel"):
        credential(root / service / "operator_token")


# KronFlow in KronIAM: one application, with its own audience, for each API. In each one, a client
# for the browser session and another to introspect. A client only serves its application.
MANIFEST = """code = "kronflow-{api}"
name = "{name}"
resource = "https://{api}.kronflow.internal"
first_party = true

[[clients]]
name = "web"
kind = "web"
redirect_uris = [{callback}]
post_logout_redirect_uris = [{logout}]
secret_file = "{api}-web.secret"

[[clients]]
name = "api"
kind = "api"
secret_file = "{api}-api.secret"
"""
APPLICATIONS = {"operational": "KronFlow", "agent": "KronFlow Agentes"}
# Client: where its service reads the identifier (_id) and the secret (_secret).
CLIENTS = {
    "operational-web": "bff/bff_operational_client",
    "agent-web": "bff/bff_agent_client",
    "operational-api": "operational/external_identity_client",
    "agent-api": "agent/external_identity_client",
}
# Identifier of the only organization of KronIAM whose people enter KronFlow.
ORGANIZATION = ("bff/bff_organization", "operational/external_identity_organization", "agent/external_identity_organization")


def initialize_kroniam(root: Path):
    postgres, kroniam, clients = root / "kroniam-postgres", root / "kroniam", root / "kroniam/clients"
    # Of the server. KronIAM never receives it.
    credential(postgres / "operator_password")
    password = credential(postgres / "password")
    write(kroniam / "database_url", f"postgresql://kroniam:{quote(password, safe='')}@kroniam-postgres:5432/kroniam")
    # Without it, the signing keys and second factors in the database cannot be read.
    if not (kroniam / "master_key").is_file():
        write(kroniam / "master_key", base64.b64encode(secrets.token_bytes(32)).decode())
    # It asks for 50 characters or more.
    if not (kroniam / "secret_key").is_file():
        write(kroniam / "secret_key", secrets.token_urlsafe(48))

    clients.mkdir(exist_ok=True)
    origin = os.environ.get("BFF_PUBLIC_ORIGIN") or "https://crm.kronflow.localhost:8443"
    for api, name in APPLICATIONS.items():
        write(clients / f"{api}.toml", MANIFEST.format(
            api=api, name=name, callback=json.dumps(origin + "/bff/callback"), logout=json.dumps(origin + "/login"),
        ))
    for client, path in CLIENTS.items():
        write(clients / f"{client}.secret", credential(root / f"{path}_secret"))
    # KronIAM leaves the public identifiers here, and it runs as another user.
    (root / "kroniam-clients").chmod(0o777)
    remote = os.environ.get("KRONIAM_CLIENT_IDS", "").strip()
    if remote:
        write_identifiers(root, dict(item.strip().partition("=")[::2] for item in remote.split(",")))


def write_identifiers(root: Path, identifiers: dict[str, str], organization: str = ""):
    if set(identifiers) != set(CLIENTS) or not all(identifiers.values()):
        raise SystemExit(f"KronIAM must give one identifier to each client: {', '.join(CLIENTS)}")
    organization = os.environ.get("KRONIAM_ORGANIZATION", "").strip() or organization
    try:
        organization = str(UUID(organization))
    except ValueError:
        raise SystemExit("KRONIAM_ORGANIZATION must be the identifier (UUID) of the organization of KronIAM") from None
    for client, path in CLIENTS.items():
        write(root / f"{path}_id", identifiers[client])
    for path in ORGANIZATION:
        write(root / path, organization)


def connect_clients(root: Path = Path("/bootstrap")):
    """After the registration in the local KronIAM."""
    found = {path.name: path.read_text(encoding="utf-8") for path in (root / "kroniam-clients").iterdir()}
    write_identifiers(root, organization=found.pop("organization", ""), identifiers=found)


def rotate_client(client: str, root: Path = Path("/bootstrap")):
    if client not in CLIENTS:
        raise SystemExit(f"Usage: rotate client name. Names: {', '.join(CLIENTS)}")
    (root / f"{CLIENTS[client]}_secret").unlink(missing_ok=True)
    initialize_kroniam(root)
    print(f"rotate client {client}: done. KronIAM accepts it after kroniam-init")


def change_pair(action: str, caller: str, receiver: str, root: Path = Path("/bootstrap")):
    if action not in ("rotate", "retire") or (caller, receiver) not in PAIRS:
        raise SystemExit(f"Usage: rotate|retire caller receiver. Pairs: {', '.join(' '.join(pair) for pair in PAIRS)}")
    sent, accepted, variable = PAIRS[caller, receiver]
    if action == "retire":
        write(root / accepted, (root / sent).read_text(encoding="utf-8"))
    elif variable and os.environ.get(variable):
        raise SystemExit(f"{variable} sets this credential: change it there")
    else:
        (root / sent).unlink(missing_ok=True)
        initialize_pairs(root)
    print(f"{action} {caller} {receiver}: done")


def initialize(root: Path = Path("/bootstrap")):
    postgres = root / "postgres"
    iam = root / "iam"
    operational = root / "operational"
    initialize_redis(root)

    legacy_volume = (postgres / "password").is_file() and not (postgres / "user").is_file()
    identity(postgres / "user", "POSTGRES_USER", POSTGRES_USER, LEGACY_POSTGRES_USER, legacy_volume)
    database_name = identity(postgres / "database", "POSTGRES_DB", POSTGRES_DB, LEGACY_POSTGRES_DB, legacy_volume)
    # The operator's superuser. No service receives it: database_roles.sql gives each its own role.
    credential(postgres / "password", "POSTGRES_PASSWORD")

    def target(service: str) -> str:
        role = write(postgres / f"{service}_role", f"kronflow_{service}_service")
        password = credential(postgres / f"{service}_password")
        return f"{role}:{quote(password, safe='')}@postgres:5432/{quote(database_name, safe='')}"

    auth_target, operational_target = target("auth"), target("operational")
    write(iam / "database_url", os.environ.get("DATABASE_URL") or f"postgresql://{auth_target}")
    write(
        operational / "database_url",
        os.environ.get("OPERATIONAL_DATABASE_URL") or f"postgresql+psycopg://{operational_target}",
    )
    credential(iam / "django_secret_key", "DJANGO_SECRET_KEY")
    credential(iam / "signing_key_encryption_key", "SIGNING_KEY_ENCRYPTION_KEY")
    credential(iam / "bootstrap_admin_password")
    # Fernet key. To rotate it, put the new one first and a comma: see backend/bff/README.md.
    keys = root / "bff/bff_session_keys"
    if not keys.is_file():
        write(keys, base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    initialize_pairs(root)
    initialize_kroniam(root)


if __name__ == "__main__":
    if sys.argv[1:] == ["clients"]:
        connect_clients()
    elif sys.argv[1:3] == ["rotate", "client"] and len(sys.argv) == 4:
        rotate_client(sys.argv[3])
    elif len(sys.argv) == 4:
        change_pair(*sys.argv[1:])
    else:
        initialize()
