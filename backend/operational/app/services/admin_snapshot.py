"""Tables of the companies, their people and their roles.

They live in their own schema, outside Base and every tenant schema. See admin_migrations.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.types import TypeDecorator

SCHEMA = "product_admin"
# A set of rows is written in any order and checked as a whole, still inside the transaction.
DEFERRABLE = {"deferrable": True, "initially": "IMMEDIATE"}
metadata = MetaData(schema=SCHEMA)


class Moment(TypeDecorator):
    """timestamptz in PostgreSQL, canonical UTC ISO text everywhere else."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(
            self.impl if dialect.name == "postgresql" else String(40)
        )

    def process_bind_param(self, value, dialect):
        if value is None or dialect.name != "postgresql":
            return value
        return datetime.fromisoformat(value)

    def process_result_value(self, value, dialect):
        if value is None or dialect.name != "postgresql":
            return value
        return value.astimezone(timezone.utc).isoformat()


def bind(engine):
    """Offline checks use SQLite, which has no schemas."""
    if (
        engine.dialect.name == "postgresql"
        or "schema_translate_map" in engine.get_execution_options()
    ):
        return engine
    return engine.execution_options(schema_translate_map={SCHEMA: None})


def table(name, *fields):
    return Table(
        name,
        metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=False),
        *fields,
    )


def text(name, size, optional=False):
    return Column(name, String(size), nullable=optional)


def moment(name, optional=False):
    return Column(name, Moment, nullable=optional)


def ref(name, target, optional=False, index=False):
    return Column(
        name,
        BigInteger,
        ForeignKey(target + ".id", **DEFERRABLE),
        nullable=optional,
        index=index,
    )


def timestamps():
    return moment("created_at"), moment("updated_at")


# What an import of Auth left, in versions that still had it. Nobody writes it any more.
manifest = table("manifest", text("version", 32), text("digest", 64))
actors = table(
    "actors",
    text("issuer", 255),
    text("subject", 32),
    Column("is_active", Boolean, nullable=False),
    UniqueConstraint("issuer", "subject"),
)
permissions = table(
    "permissions",
    text("code", 96),
    text("resource", 64),
    text("action", 64),
    text("description", 255),
    moment("created_at"),
    UniqueConstraint("code"),
)
tenants = table(
    "tenants",
    text("slug", 120),
    text("name", 180),
    text("legal_name", 220),
    text("tax_id", 64),
    text("logo_url", 200),
    text("country", 2),
    text("privacy_jurisdiction", 16),
    text("dpo_contact_email", 254),
    text("privacy_policy_url", 200),
    text("status", 16),
    text("plan", 24),
    text("subscription_status", 24),
    text("subscription_provider", 64),
    text("subscription_external_id", 160),
    moment("subscription_current_period_end", True),
    moment("pending_purge_at", True),
    moment("purge_after", True),
    ref("created_by_id", "actors", True),
    *timestamps(),
    UniqueConstraint("slug"),
)
memberships = table(
    "memberships",
    ref("tenant_id", "tenants"),
    ref("user_id", "actors", index=True),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    moment("joined_at", True),
    moment("revoked_at", True),
    *timestamps(),
    UniqueConstraint("tenant_id", "user_id"),
    UniqueConstraint("tenant_id", "id"),
)
roles = table(
    "roles",
    ref("tenant_id", "tenants"),
    text("code", 64),
    text("name", 128),
    text("description", 255),
    Column("is_system", Boolean, nullable=False),
    *timestamps(),
    UniqueConstraint("tenant_id", "code"),
    UniqueConstraint("tenant_id", "id"),
)
invitations = table(
    "invitations",
    ref("tenant_id", "tenants", index=True),
    text("email", 254),
    text("role_code", 64),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    ref("accepted_by_id", "actors", True),
    moment("expires_at"),
    moment("accepted_at", True),
    moment("rejected_at", True),
    moment("revoked_at", True),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_code"], ["roles.tenant_id", "roles.code"], **DEFERRABLE
    ),
)
role_permissions = table(
    "role_permissions",
    ref("tenant_id", "tenants", index=True),
    Column("role_id", BigInteger, nullable=False),
    ref("permission_id", "permissions"),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], **DEFERRABLE
    ),
    UniqueConstraint("role_id", "permission_id"),
)
membership_roles = table(
    "membership_roles",
    ref("tenant_id", "tenants", index=True),
    Column("role_id", BigInteger, nullable=False),
    Column("membership_id", BigInteger, nullable=False),
    moment("created_at"),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["roles.tenant_id", "roles.id"], **DEFERRABLE
    ),
    ForeignKeyConstraint(
        ["tenant_id", "membership_id"],
        ["memberships.tenant_id", "memberships.id"],
        **DEFERRABLE,
    ),
    UniqueConstraint("membership_id", "role_id"),
)

writer = Table(
    "writer",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("mode", String(24), nullable=False),
    # Grew with each change of writer, in versions that still had Auth.
    Column("revision", Integer, nullable=False),
)

GLOBAL = (actors, permissions)
SCOPED = (tenants, memberships, roles, invitations, role_permissions, membership_roles)


class SnapshotError(ValueError):
    """The rows are not the ones that the caller saw, or the store does not allow it."""
