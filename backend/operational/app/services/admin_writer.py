"""Single writer of tenants, memberships, roles and permissions, never tenant schemas.

`dispatch` moves the writer between Auth and the product, comparing everything.
`change` and `settle` write rows, touching only the tenants and actors involved.
"""

import hashlib
import json
import time
from collections import defaultdict
from contextlib import contextmanager

from sqlalchemy import Column, Float, ForeignKey, String, Table, Text, false, or_, select, text
from sqlalchemy.exc import IntegrityError

from app.services import admin_snapshot as s

changes = Table(
    "changes",
    s.metadata,
    Column("id", String(32), primary_key=True),
    Column("created_at", Float, nullable=False),
    # Kept only until Auth confirms or discards the change.
    Column("inverse", Text, nullable=False),
)
# One open change per tenant and per actor. Unrelated tenants never wait for each other.
reservations = Table(
    "reservations",
    s.metadata,
    Column("scope", String(32), primary_key=True),
    Column("change_id", String(32), ForeignKey("changes.id"), nullable=False, index=True),
)
STALE_SECONDS = 15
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
        "api_keys.manage",
        "signing_keys.rotate",
        "service_accounts.manage",
    ]
)


def require(condition):
    if not condition:
        raise s.SnapshotError("administrative state conflict")


def dump(rows):
    doc = {"version": s.VERSION}
    for table in TABLES:
        doc[table.name] = [
            rows[table][key] for key in sorted(rows[table])
        ]
    return json.dumps(doc, sort_keys=True).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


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


def validate_row(table, old, new):
    """Rules between two versions of one row. Each side may be missing."""
    if old and new:
        if table in s.SCOPED[1:]:
            require(old["tenant_id"] == new["tenant_id"])
        if table is s.memberships:
            require(old["user_id"] == new["user_id"])
        if table is s.permissions:
            require(old["code"] == new["code"])
        if table is s.invitations and old["status"] != "pending":
            require(old["status"] == new["status"])
            require(old["accepted_by_id"] == new["accepted_by_id"])
    if new and table is s.tenants:
        require(new["plan"] in {"free", "starter", "pro", "enterprise"})


def validate_transition(before, after):
    owners = {
        m["tenant_id"]
        for m in access(after)["members"].values()
        if "TENANT_OWNER" in m["roles"]
    }
    for key, tenant in after[s.tenants].items():
        require(tenant["status"] != "active" or key in owners)
    for table in TABLES:
        for key, row in after[table].items():
            validate_row(table, before[table].get(key), row)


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


def apply_delta(conn, before, after):
    for table in reversed(TABLES):
        removed = before[table].keys() - after[table].keys()
        if removed:
            conn.execute(table.delete().where(table.c.id.in_(removed)))
    for table in TABLES:
        for key, record in after[table].items():
            old = before[table].get(key)
            if old is None:
                conn.execute(table.insert().values(**record))
            elif old != record:
                conn.execute(table.update().where(table.c.id == key).values(**record))
    s.write_group(conn, TABLES, after, True)


def load_access(conn, members, plans):
    """Decisions for the memberships and tenants matching two conditions, never for everyone."""

    def load(table, where):
        return {
            r["id"]: dict(r) for r in conn.execute(select(table).where(where)).mappings()
        }

    chosen = select(s.memberships.c.id).where(members)
    scope = select(s.memberships.c.tenant_id).where(members)
    rows = {
        s.memberships: load(s.memberships, members),
        s.actors: load(
            s.actors, s.actors.c.id.in_(select(s.memberships.c.user_id).where(members))
        ),
        s.tenants: load(s.tenants, or_(plans, s.tenants.c.id.in_(scope))),
        s.permissions: {
            r["id"]: dict(r) for r in conn.execute(select(s.permissions)).mappings()
        },
        s.roles: load(s.roles, s.roles.c.tenant_id.in_(scope)),
        s.role_permissions: load(
            s.role_permissions, s.role_permissions.c.tenant_id.in_(scope)
        ),
        s.membership_roles: load(
            s.membership_roles, s.membership_roles.c.membership_id.in_(chosen)
        ),
    }
    return access(rows)


def open_changes(conn, scopes=None):
    query = select(reservations.c.change_id).distinct()
    if scopes is not None:
        query = query.where(reservations.c.scope.in_(scopes))
    return set(conn.scalars(query))


def lookup(engine, memberships=(), tenants=()):
    """What the product decides now for some memberships and tenants."""
    with s.bind(engine).connect() as conn:
        if conn.dialect.name == "postgresql":
            # One instant: a proposal discarded halfway must never be returned.
            conn = conn.execution_options(isolation_level="REPEATABLE READ")
        mode = conn.scalar(select(s.writer.c.mode))
        require(mode in {"product", "frozen_product"})
        related = conn.execute(
            select(s.memberships.c.tenant_id, s.memberships.c.user_id).where(
                s.memberships.c.id.in_(memberships)
            )
        ).all()
        scopes = {f"t:{key}" for key in tenants}
        scopes |= {f"t:{row.tenant_id}" for row in related}
        scopes |= {f"a:{row.user_id}" for row in related}
        waiting = open_changes(conn, scopes)
        if waiting:
            raise Pending(waiting)
        return load_access(
            conn, s.memberships.c.id.in_(memberships), s.tenants.c.id.in_(tenants)
        )


def parse_edits(items):
    require(isinstance(items, list) and items)
    names = {table.name: table for table in TABLES}
    edits = {}
    for item in items:
        require(isinstance(item, dict) and set(item) == {"table", "old", "new"})
        table, old, new = names.get(item["table"]), item["old"], item["new"]
        require(table is not None and (old or new) and old != new)
        for row in (old, new):
            if row is not None:
                s.check_row(table, row)
        key = (old or new)["id"]
        require((table, key) not in edits and (not old or not new or old["id"] == new["id"]))
        validate_row(table, old, new)
        edits[table, key] = old, new
    return edits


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


def change(engine, change_id, items):
    """Apply one Auth transaction as a proposal that `settle` confirms or reverts.

    Retries are harmless: a repeated proposal no longer matches the rows it saw.
    """
    require(isinstance(change_id, str) and len(change_id) == 32)
    edits = parse_edits(items)
    tenants, actors, wide, single = set(), set(), set(), set()
    for (table, key), (old, new) in edits.items():
        row = new or old
        if table is s.tenants:
            tenants.add(key)
            if not old or not new or old["status"] != new["status"]:
                wide.add(key)
        elif table is s.actors:
            actors.add(key)
        elif table in s.SCOPED:
            tenants.add(row["tenant_id"])
            if table in (s.roles, s.role_permissions):
                wide.add(row["tenant_id"])
            elif table is s.memberships:
                single.add(key)
            elif table is s.membership_roles:
                single.add(row["membership_id"])
    people = {
        (new or old)["user_id"] for (t, _), (old, new) in edits.items() if t is s.memberships
    }
    with s.bind(engine).begin() as conn:
        # Shared with other changes, exclusive against a change of writer.
        require(conn.scalar(select(s.writer.c.mode).with_for_update(read=True)) == "product")
        try:
            with conn.begin_nested():
                conn.execute(changes.insert().values(id=change_id, created_at=time.time(), inverse=json.dumps([
                    {"table": table.name, "old": new, "new": old}
                    for (table, _), (old, new) in edits.items()
                ])))
        except IntegrityError:
            raise s.SnapshotError("repeated change") from None
        reserve(
            conn,
            change_id,
            {f"a:{key}" for key in actors | people}
            | {f"t:{key}" for key in tenants}
            | ({"p"} if any(table is s.permissions for table, _ in edits) else set()),
        )
        # With the actor reserved, nobody can add or remove one of their memberships.
        related = set(
            conn.scalars(
                select(s.memberships.c.tenant_id).where(s.memberships.c.user_id.in_(actors))
            )
        ) - tenants
        reserve(conn, change_id, {f"t:{key}" for key in related})
        tenants |= related
        members = or_(
            false(),
            s.memberships.c.id.in_(single),
            s.memberships.c.tenant_id.in_(wide),
            s.memberships.c.user_id.in_(actors),
        )
        before = load_access(conn, members, false())["members"]
        write(conn, edits)
        after = load_access(conn, members, s.tenants.c.id.in_(tenants))
        orphans = select(s.tenants.c.id).where(
            s.tenants.c.id.in_(tenants),
            s.tenants.c.status == "active",
            ~select(s.memberships.c.id)
            .join(s.actors, s.actors.c.id == s.memberships.c.user_id)
            .join(s.membership_roles, s.membership_roles.c.membership_id == s.memberships.c.id)
            .join(s.roles, s.roles.c.id == s.membership_roles.c.role_id)
            .where(
                s.memberships.c.tenant_id == s.tenants.c.id,
                s.memberships.c.status == "active",
                s.actors.c.is_active,
                s.roles.c.code == "TENANT_OWNER",
            )
            .exists(),
        )
        require(conn.execute(orphans.limit(1)).first() is None)
        lost = set()
        for key, member in before.items():
            now = after["members"].get(key, {"roles": [], "permissions": []})
            if any(set(member[k]) - set(now[k]) for k in ("roles", "permissions")):
                lost.add(member["user_id"])
        return {"access": after, "lost": sorted(lost)}


def settle(engine, change_id, commit):
    """Auth committed, or did not. Unknown changes were already settled."""
    require(isinstance(commit, bool))
    with s.bind(engine).begin() as conn:
        conn.execute(select(s.writer.c.mode).with_for_update(read=True))
        row = conn.execute(
            select(changes.c.inverse).where(changes.c.id == change_id).with_for_update()
        ).one_or_none()
        if row is None:
            return {"settled": False}
        if not commit:
            names = {table.name: table for table in TABLES}
            write(conn, {
                (names[item["table"]], (item["old"] or item["new"])["id"]): (item["old"], item["new"])
                for item in json.loads(row.inverse)
            })
        conn.execute(reservations.delete().where(reservations.c.change_id == change_id))
        conn.execute(changes.delete().where(changes.c.id == change_id))
        return {"settled": True}


def dispatch(engine, action, revision=None, snapshot=None, expected=None):
    """Move the writer. Only these operator actions read and compare the whole dataset."""
    with s.bind(engine).begin() as conn:
        lock = select(s.writer)
        state = conn.execute(lock if action in {"status", "compare"} else lock.with_for_update()).mappings().one()
        mode, rev = state["mode"], state["revision"]
        report = {"mode": mode, "revision": rev, "pending": sorted(open_changes(conn))}
        if action == "status":
            old = changes.c.created_at < time.time() - STALE_SECONDS
            report["stale"] = sorted(conn.scalars(select(changes.c.id).where(old)))
            return report
        rows = {
            t: {r["id"]: dict(r) for r in conn.execute(select(t)).mappings()}
            for t in TABLES
        }
        if action != "compare":
            require(revision == rev)
            if report["pending"]:
                raise Pending(report["pending"])
            checksum = digest(dump(rows))
            if action == "freeze" and mode in {"auth", "product"}:
                mode = "frozen_" + mode
            elif action == "sync" and mode == "frozen_auth" and snapshot is not None:
                candidate = s.parse_snapshot(json.dumps(snapshot).encode())
                validate_transition(rows, candidate)
                with checked_together(conn):
                    apply_delta(conn, rows, candidate)
                rows = candidate
            elif action in {"activate", "rollback"}:
                require(
                    mode
                    == ("frozen_auth" if action == "activate" else "frozen_product")
                )
                require(expected == checksum)
                validate_transition(rows, rows)
                mode = "product" if action == "activate" else "auth"
            elif action == "cancel" and mode.startswith("frozen_"):
                mode = mode.removeprefix("frozen_")
            else:
                raise s.SnapshotError("invalid writer transition")
            rev += 1
            conn.execute(
                s.writer.update().where(s.writer.c.id == 1).values(mode=mode, revision=rev)
            )
        return {
            **report,
            "mode": mode,
            "revision": rev,
            "digest": digest(dump(rows)),
            "access": digest(json.dumps(access(rows), sort_keys=True).encode()),
        }
