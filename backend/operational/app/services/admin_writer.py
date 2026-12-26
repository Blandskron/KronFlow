"""Writes companies, memberships, roles and permissions, never tenant schemas.

Each row is compared with what the caller saw, and one change at a time reaches each company and person.
"""

from collections import defaultdict
from contextlib import contextmanager

from sqlalchemy import Column, Float, ForeignKey, String, Table, Text, select, text
from sqlalchemy.exc import IntegrityError

from app.services import admin_snapshot as s

changes = Table(
    "changes",
    s.metadata,
    Column("id", String(32), primary_key=True),
    Column("created_at", Float, nullable=False),
    # Always empty: how to undo a change was only for the ones that Auth had to confirm.
    Column("inverse", Text, nullable=False),
)
# One open change per tenant and per actor. Unrelated tenants never wait for each other.
reservations = Table(
    "reservations",
    s.metadata,
    Column("scope", String(32), primary_key=True),
    Column("change_id", String(32), ForeignKey("changes.id"), nullable=False, index=True),
)
TABLES = s.GLOBAL + s.SCOPED
ENTITLEMENTS = frozenset(
    [
        "users.read",
        "users.create",
        "roles.assign",
        "agents.create",
        "whatsapp.connect",
        "crm.manage",
        "audit.read",
        "auth.verify_token",
        "sessions.validate",
        "tenants.read",
        "tenants.manage",
        "members.manage",
        "signing_keys.rotate",
    ]
)


def require(condition):
    if not condition:
        raise s.SnapshotError("administrative state conflict")


class Pending(s.SnapshotError):
    """Another change on the same tenant or actor still waits for its outcome."""

    def __init__(self, ids):
        super().__init__("change pending")
        self.ids = sorted(ids)


def access(rows):
    grants = defaultdict(set)
    assignments = defaultdict(list)
    for link in rows[s.role_permissions].values():
        grants[link["role_id"]].add(rows[s.permissions][link["permission_id"]]["code"])
    for link in rows[s.membership_roles].values():
        assignments[link["membership_id"]].append(link["role_id"])
    plans = {}
    for key, tenant in rows[s.tenants].items():
        allowed = {
            "active": ENTITLEMENTS,
            "suspended": {"tenants.read", "tenants.manage"},
        }.get(tenant["status"], ())
        plans[str(key)] = {
            "plan": tenant["plan"],
            "status": tenant["subscription_status"],
            "entitlements": sorted(allowed),
            "current_period_end": tenant["subscription_current_period_end"],
            "requires_paid_plan": False,
        }
    members = {}
    for key, member in rows[s.memberships].items():
        tid = str(member["tenant_id"])
        active = (
            member["status"] == "active"
            and rows[s.actors][member["user_id"]]["is_active"]
        )
        ids = assignments[key] if active else []
        raw = set().union(*(grants[role] for role in ids))
        members[str(key)] = {
            "tenant_id": member["tenant_id"],
            "user_id": member["user_id"],
            "roles": sorted(rows[s.roles][role]["code"] for role in ids),
            "permissions": sorted(raw.intersection(plans[tid]["entitlements"])),
        }
    return {"members": members, "plans": plans}


@contextmanager
def checked_together(conn):
    """Check references once every row is in place, before anything is accepted."""

    def constraints(mode):
        if conn.dialect.name == "postgresql":
            conn.execute(text(f"SET CONSTRAINTS ALL {mode}"))

    constraints("DEFERRED")
    try:
        yield
        constraints("IMMEDIATE")
    except IntegrityError:
        raise s.SnapshotError("administrative state conflict") from None


def open_changes(conn, scopes=None):
    query = select(reservations.c.change_id).distinct()
    if scopes is not None:
        query = query.where(reservations.c.scope.in_(scopes))
    return set(conn.scalars(query))


def reserve(conn, change_id, scopes):
    for scope in sorted(scopes):
        try:
            with conn.begin_nested():
                conn.execute(reservations.insert().values(scope=scope, change_id=change_id))
        except IntegrityError:
            # Empty when it settled meanwhile: the caller only has to try again.
            raise Pending(open_changes(conn, [scope])) from None


def write(conn, edits):
    """Compare each row with what the caller saw, then write. Any difference stops everything."""
    for table in TABLES:
        expected = {key: old for (t, key), (old, _) in edits.items() if t is table}
        if expected:
            query = select(table).where(table.c.id.in_(expected)).with_for_update()
            actual = {r["id"]: dict(r) for r in conn.execute(query).mappings()}
            require(actual == {key: old for key, old in expected.items() if old})
    with checked_together(conn):
        for table in reversed(TABLES):
            gone = [key for (t, key), (_, new) in edits.items() if t is table and not new]
            if gone:
                conn.execute(table.delete().where(table.c.id.in_(gone)))
        for table in TABLES:
            for (t, key), (old, new) in edits.items():
                if t is table and new:
                    statement = (
                        table.update().where(table.c.id == key) if old else table.insert()
                    )
                    conn.execute(statement.values(**new))
