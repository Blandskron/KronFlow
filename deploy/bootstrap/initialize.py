import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote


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


def initialize():
    postgres = Path("/bootstrap/postgres")
    iam = Path("/bootstrap/iam")
    operational = Path("/bootstrap/operational")
    agent = Path("/bootstrap/agent")
    channel = Path("/bootstrap/channel")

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
