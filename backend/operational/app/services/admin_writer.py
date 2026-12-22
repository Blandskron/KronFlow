"""Bounded, offline-enabled cutover of one administrative dataset, never tenant schemas."""

import hashlib
import json
from collections import defaultdict

from sqlalchemy import Column, Integer, MetaData, String, Table, select

from app.services import admin_snapshot as s

gate = Table(
    "admin_writer",
    MetaData(),
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("mode", String(24), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("previous", String(64)),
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
        doc[table.name.removeprefix("shadow_")] = [
            rows[table][key] for key in sorted(rows[table])
        ]
    return json.dumps(doc, sort_keys=True).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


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


def validate_transition(before, after):
    owners = {
        m["tenant_id"]
        for m in access(after)["members"].values()
        if "TENANT_OWNER" in m["roles"]
    }
    for key, tenant in after[s.tenants].items():
        require(tenant["status"] != "active" or key in owners)
        require(tenant["plan"] in {"free", "starter", "pro", "enterprise"})
    for key, previous in before[s.invitations].items():
        current = after[s.invitations].get(key)
        if previous["status"] != "pending" and current:
            require(current["status"] == previous["status"])
            require(current["accepted_by_id"] == previous["accepted_by_id"])
    for table in s.SCOPED[1:]:
        for key in before[table].keys() & after[table].keys():
            require(before[table][key]["tenant_id"] == after[table][key]["tenant_id"])
    for key in before[s.memberships].keys() & after[s.memberships].keys():
        require(
            before[s.memberships][key]["user_id"]
            == after[s.memberships][key]["user_id"]
        )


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
    conn.execute(
        s.manifest.update()
        .where(s.manifest.c.id == 1)
        .values(digest=digest(dump(after)))
    )


def dispatch(engine, action, revision=None, snapshot=None, expected=None):
    """Serialize transitions and data under the same lock. No token material crosses this boundary."""
    with engine.begin() as conn:
        manifest = conn.execute(select(s.manifest).with_for_update()).mappings().one()
        require(manifest["version"] == s.VERSION)
        gate.create(conn, checkfirst=True)
        state = conn.execute(select(gate).with_for_update()).mappings().one_or_none()
        if not state:
            conn.execute(gate.insert().values(id=1, mode="auth", revision=0))
            state = {"mode": "auth", "revision": 0, "previous": None}
        mode, rev, previous = state["mode"], state["revision"], state["previous"]
        rows = {
            t: {r["id"]: dict(r) for r in conn.execute(select(t)).mappings()}
            for t in TABLES
        }
        checksum = digest(dump(rows))
        require(manifest["digest"] == checksum)
        if action != "status":
            require(revision == rev)
            if previous:
                # A lost acknowledgement is resolved from the durable Django projection.
                require(action == "settle" and snapshot is not None)
                confirmed = s.parse_snapshot(json.dumps(snapshot).encode())
                stamp = digest(dump(confirmed))
                require(stamp in {previous, checksum})
                if stamp != checksum:
                    apply_delta(conn, rows, confirmed)
                    rows = confirmed
                previous = None
            elif action == "freeze" and mode in {"auth", "product"}:
                mode = "frozen_" + mode
            elif action in {"sync", "prepare"}:
                require(mode == ("frozen_auth" if action == "sync" else "product"))
                require(snapshot is not None)
                candidate = s.parse_snapshot(json.dumps(snapshot).encode())
                validate_transition(rows, candidate)
                if action == "prepare":
                    previous = checksum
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
                gate.update()
                .where(gate.c.id == 1)
                .values(mode=mode, revision=rev, previous=previous)
            )
        return {
            "mode": mode,
            "revision": rev,
            "pending": previous is not None,
            "digest": digest(dump(rows)),
            "access": access(rows),
        }
