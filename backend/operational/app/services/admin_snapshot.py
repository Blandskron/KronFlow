"""Offline shadow tables. Intentionally absent from Base, API startup and authorization."""

import hashlib
import json
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    select,
)

VERSION = "kronflow-admin/v1"
metadata = MetaData()


def table(name, *fields):
    return Table(
        "shadow_" + name,
        metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=False),
        *fields,
    )


def text(name, size, optional=False):
    return Column(name, String(size), nullable=optional)


def ref(name, target, optional=False):
    return Column(
        name, BigInteger, ForeignKey("shadow_" + target + ".id"), nullable=optional
    )


def timestamps():
    return text("created_at", 40), text("updated_at", 40)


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
    text("created_at", 40),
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
    text("subscription_current_period_end", 40, True),
    text("pending_purge_at", 40, True),
    text("purge_after", 40, True),
    ref("created_by_id", "actors", True),
    *timestamps(),
    UniqueConstraint("slug"),
)
memberships = table(
    "memberships",
    ref("tenant_id", "tenants"),
    ref("user_id", "actors"),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    text("joined_at", 40, True),
    text("revoked_at", 40, True),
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
    ref("tenant_id", "tenants"),
    text("email", 254),
    text("role_code", 64),
    text("status", 16),
    ref("invited_by_id", "actors", True),
    ref("accepted_by_id", "actors", True),
    text("expires_at", 40),
    text("accepted_at", 40, True),
    text("rejected_at", 40, True),
    text("revoked_at", 40, True),
    text("created_at", 40),
    ForeignKeyConstraint(
        ["tenant_id", "role_code"], ["shadow_roles.tenant_id", "shadow_roles.code"]
    ),
)
role_permissions = table(
    "role_permissions",
    ref("tenant_id", "tenants"),
    Column("role_id", BigInteger, nullable=False),
    ref("permission_id", "permissions"),
    text("created_at", 40),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["shadow_roles.tenant_id", "shadow_roles.id"]
    ),
    UniqueConstraint("role_id", "permission_id"),
)
membership_roles = table(
    "membership_roles",
    ref("tenant_id", "tenants"),
    Column("role_id", BigInteger, nullable=False),
    Column("membership_id", BigInteger, nullable=False),
    text("created_at", 40),
    ForeignKeyConstraint(
        ["tenant_id", "role_id"], ["shadow_roles.tenant_id", "shadow_roles.id"]
    ),
    ForeignKeyConstraint(
        ["tenant_id", "membership_id"],
        ["shadow_memberships.tenant_id", "shadow_memberships.id"],
    ),
    UniqueConstraint("membership_id", "role_id"),
)

GLOBAL = (actors, permissions)
SCOPED = (tenants, memberships, roles, invitations, role_permissions, membership_roles)
STATES = {
    tenants: {"active", "suspended", "archived", "pending_purge"},
    memberships: {"active", "suspended", "invited", "revoked"},
    invitations: {"pending", "accepted", "rejected", "expired", "revoked"},
}


class SnapshotError(ValueError):
    pass


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SnapshotError("duplicate JSON key")
        result[key] = value
    return result


def valid(column, value):
    if value is None:
        return column.nullable
    if isinstance(column.type, BigInteger):
        return type(value) is int and 0 < value < 2**63
    if isinstance(column.type, Boolean):
        return type(value) is bool
    if not isinstance(value, str) or len(value) > column.type.length or "\x00" in value:
        return False
    if column.name.endswith("_at") or column.name == "subscription_current_period_end":
        try:
            return datetime.fromisoformat(value).tzinfo is not None
        except ValueError:
            return False
    return True


def parse_snapshot(raw):
    try:
        doc = json.loads(raw, object_pairs_hook=unique_keys)
    except (UnicodeError, json.JSONDecodeError):
        raise SnapshotError("invalid JSON") from None
    tables = GLOBAL + SCOPED
    if (
        not isinstance(doc, dict)
        or doc.get("version") != VERSION
        or set(doc) != {"version", *(t.name.removeprefix("shadow_") for t in tables)}
    ):
        raise SnapshotError("invalid version or sections")
    rows = {}
    for target in tables:
        items = doc[target.name.removeprefix("shadow_")]
        if not isinstance(items, list):
            raise SnapshotError("expected list")
        rows[target] = {}
        for item in items:
            if (
                not isinstance(item, dict)
                or set(item) != set(target.c.keys())
                or not all(valid(col, item[col.name]) for col in target.c)
            ):
                raise SnapshotError(f"invalid fields in {target.name}")
            if target is actors and (
                item["issuer"] != "kronflow-auth" or item["subject"] != str(item["id"])
            ):
                raise SnapshotError("invalid legacy actor")
            if target in STATES and item["status"] not in STATES[target]:
                raise SnapshotError("invalid status")
            if (
                target is memberships
                and item["revoked_at"]
                and item["status"] not in {"revoked", "suspended"}
            ):
                raise SnapshotError("inconsistent revocation")
            if item["id"] in rows[target]:
                raise SnapshotError(f"duplicate id in {target.name}")
            rows[target][item["id"]] = item
    # Validate every unique and foreign key, including tenant pairs, before the first write.
    indexes = {}
    for target in tables:
        for constraint in target.constraints:
            if isinstance(constraint, UniqueConstraint):
                keys = tuple(constraint.columns.keys())
                index = {tuple(row[k] for k in keys) for row in rows[target].values()}
                if len(index) != len(rows[target]):
                    raise SnapshotError(f"duplicate in {target.name}")
                indexes[target, keys] = index
    for target in tables:
        for fk in target.foreign_key_constraints:
            keys = tuple(e.column.name for e in fk.elements)
            index = (
                rows[fk.referred_table]
                if keys == ("id",)
                else indexes[fk.referred_table, keys]
            )
            for row in rows[target].values():
                values = tuple(row[e.parent.name] for e in fk.elements)
                if values == (None,):
                    continue
                if (values[0] if keys == ("id",) else values) not in index:
                    raise SnapshotError(f"orphan or tenant mismatch in {target.name}")
    return rows


def write_group(conn, group, expected, resume):
    for target in group:
        if resume:
            actual = {r["id"]: dict(r) for r in conn.execute(select(target)).mappings()}
            if actual != expected[target]:
                raise SnapshotError(f"destination drift in {target.name}")
        elif expected[target]:
            conn.execute(target.insert(), list(expected[target].values()))


def import_snapshot(engine, raw):
    """Commit global rows once and each tenant atomically. Never update or delete."""
    rows = parse_snapshot(raw)
    digest = hashlib.sha256(raw).hexdigest()
    batches = {key: {t: {} for t in SCOPED} for key in rows[tenants]}
    for target in SCOPED:
        for key, row in rows[target].items():
            batches[row.get("tenant_id", key)][target][key] = row
    with engine.begin() as conn:
        metadata.create_all(conn)
        current = conn.execute(select(manifest)).mappings().one_or_none()
        if current is None:
            if any(
                conn.execute(select(t.c.id).limit(1)).first() for t in GLOBAL + SCOPED
            ):
                raise SnapshotError("unmanaged destination")
            conn.execute(manifest.insert().values(id=1, version=VERSION, digest=digest))
        elif current["digest"] != digest or current["version"] != VERSION:
            raise SnapshotError("different snapshot")
        write_group(conn, GLOBAL, rows, current is not None)
        completed = set(conn.scalars(select(tenants.c.id)))
        if not completed <= batches.keys():
            raise SnapshotError("unexpected tenant")
        if completed:
            committed = {
                target: {
                    key: row
                    for key, row in rows[target].items()
                    if row.get("tenant_id", key) in completed
                }
                for target in SCOPED
            }
            write_group(conn, SCOPED, committed, True)
    for key, batch in batches.items():
        if key not in completed:
            with engine.begin() as conn:
                write_group(conn, SCOPED, batch, False)
    with engine.begin() as conn:
        write_group(conn, GLOBAL + SCOPED, rows, True)
    return {
        "inactive_actors": sum(not row["is_active"] for row in rows[actors].values()),
        "tenants": {
            key: {
                **{t.name: len(batch[t]) for t in SCOPED},
                "status": batch[tenants][key]["status"],
                "revoked": sum(
                    r["status"] == "revoked" for r in batch[memberships].values()
                ),
            }
            for key, batch in batches.items()
        },
    }
