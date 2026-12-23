import hashlib
import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlsplit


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
# "%R~" is read only. kronflow:bff:* is reserved for the browser sessions: nobody here reaches it.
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


def initialize(root: Path = Path("/bootstrap")):
    postgres = root / "postgres"
    iam = root / "iam"
    operational = root / "operational"
    agent = root / "agent"
    channel = root / "channel"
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
    token = credential(iam / "operational_internal_token", "OPERATIONAL_INTERNAL_TOKEN")
    write(operational / "internal_token", token)
    write(agent / "internal_token", token)
    baileys_token = credential(channel / "internal_token", "BAILEYS_INTERNAL_TOKEN")
    for service in (iam, operational, agent):
        write(service / "baileys_internal_token", baileys_token)


if __name__ == "__main__":
    initialize()
