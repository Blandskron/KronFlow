"""One authority per actor and one product context for both APIs.

Lives in the administrative schema. Auth authorizes every actor without a row
here, and only the session backend and the APIs reach this module, never a browser.
"""

import hashlib
import hmac
import re
import time

from sqlalchemy import (
    BigInteger,
    Column,
    Float,
    Integer,
    String,
    Table,
    UniqueConstraint,
    select,
)

from app.services import admin_snapshot as s
from app.services.admin_writer import Pending, access, open_changes

links = Table(
    "identity_links",
    s.metadata,
    Column("actor_id", BigInteger, primary_key=True, autoincrement=False),
    # Released when a link is cancelled, so a wrong subject never blocks its owner.
    Column("issuer", String(255)),
    Column("subject", String(255)),
    Column("state", String(16), nullable=False),
    Column("generation", Integer, nullable=False),
    # Tokens issued at or before the last change of authority never come back.
    Column("cut_at", Float),
    UniqueConstraint("issuer", "subject"),
)
PENDING_ATTEMPTS = 10
# Who may change the company or its people needs a second factor. Owners and administrators have them.
PRIVILEGED = {"tenants.manage", "members.manage", "users.create", "roles.assign"}
SIGN_IN = re.compile(r"([0-9A-Za-z:._-]{1,64}) ([0-9]{1,12}) ([0-9a-f]{64})")
TRANSITIONS = {
    "legacy": {"linking"},
    "linking": {"legacy", "external"},
    "external": {"blocked"},
    "blocked": {"legacy", "external"},
}


class Denied(Exception):
    """The caller is known not to be authorized."""


def transition(engine, actor_id, state, generation, issuer=None, subject=None, now=None):
    """Operator-only compare-and-set. `generation` is the one the operator last saw."""
    now = time.time() if now is None else now
    with s.bind(engine).begin() as conn:
        row = conn.execute(
            select(links).where(links.c.actor_id == actor_id).with_for_update()
        ).mappings().one_or_none()
        current = dict(row) if row else {
            "actor_id": actor_id, "issuer": None, "subject": None,
            "state": "legacy", "generation": 0, "cut_at": None,
        }
        if generation != current["generation"] or state not in TRANSITIONS[current["state"]]:
            raise s.SnapshotError("identity state conflict")
        if state == "linking":
            if not issuer or not subject or issuer == "kronflow-auth":
                raise s.SnapshotError("external identity required")
            if not conn.scalar(select(s.actors.c.is_active).where(s.actors.c.id == actor_id)):
                raise s.SnapshotError("active actor required")
            taken = select(links.c.actor_id).where(
                links.c.issuer == issuer, links.c.subject == subject, links.c.actor_id != actor_id
            )
            if conn.scalar(taken) is not None:
                raise s.SnapshotError("identity already linked")
            current.update(issuer=issuer, subject=subject)
        elif issuer or subject:
            raise s.SnapshotError("identity cannot change in this transition")
        if state == "legacy":
            current.update(issuer=None, subject=None)
        # Linking and its cancellation keep Auth as the authority, so sessions survive them.
        if "external" in (state, current["state"]) or current["state"] == "blocked":
            current["cut_at"] = now
        current.update(state=state, generation=generation + 1)
        statement = links.update().where(links.c.actor_id == actor_id) if row else links.insert()
        conn.execute(statement.values(**current))
        return current["generation"]


def check_auth(engine, actor_id, issued_at=None):
    """Raise unless Auth is the authority. `issued_at` is None when Auth is about to issue."""
    with s.bind(engine).connect() as conn:
        row = conn.execute(select(links).where(links.c.actor_id == actor_id)).mappings().one_or_none()
    if row is None:
        return
    stale = issued_at is not None and row["cut_at"] is not None and issued_at <= row["cut_at"]
    if row["state"] not in {"legacy", "linking"} or stale:
        raise Denied


def second_factor_at(proof, token_digest, credentials, now=None):
    """When the person last gave a second factor, or None. Only the BFF can sign it, and for one token."""
    found = SIGN_IN.fullmatch(proof or "")
    if not found or not token_digest:
        return None
    level, at, signature = found.groups()
    message = f"kronflow-sign-in {token_digest} {level} {at}".encode()
    signed = any(
        hmac.compare_digest(hmac.new(key.encode(), message, hashlib.sha256).hexdigest(), signature)
        for key in credentials.split()
    )
    # One minute of difference between clocks.
    if not signed or level != "2" or int(at) > (time.time() if now is None else now) + 60:
        return None
    return int(at)


def external_session(engine, issuer, subject, issued_at, tenant_id=None):
    """Resolve (issuer, subject) to the actor and its live product context per active tenant.

    Without a tenant to enter, and only if nobody suspended one, the list is empty: that person may
    create a company or accept an invitation, and nothing else. The actor is None until then.
    """
    for attempt in range(PENDING_ATTEMPTS):
        try:
            return read_session(engine, issuer, subject, issued_at, tenant_id)
        except Pending:
            # Another person's edit settles in milliseconds. A lost one keeps failing closed.
            if attempt == PENDING_ATTEMPTS - 1:
                raise
            time.sleep(0.05)


def read_session(engine, issuer, subject, issued_at, tenant_id):
    with s.bind(engine).connect() as conn:
        if conn.dialect.name == "postgresql":
            conn = conn.execution_options(isolation_level="REPEATABLE READ")
        link = conn.execute(
            select(links).where(links.c.issuer == issuer, links.c.subject == subject)
        ).mappings().one_or_none()
        if link is None and tenant_id is None:
            return {"actor_id": None, "tenants": []}
        if conn.scalar(select(s.writer.c.mode)) != "product":
            raise s.SnapshotError("product administration is not authoritative")
        if link is None or link["state"] != "external" or issued_at <= link["cut_at"]:
            raise Denied

        def load(table, *where):
            return {r["id"]: dict(r) for r in conn.execute(select(table).where(*where)).mappings()}

        actor_id = link["actor_id"]
        own = [s.memberships.c.user_id == actor_id, s.memberships.c.status == "active"]
        if tenant_id is not None:
            own.append(s.memberships.c.tenant_id == tenant_id)
        memberships = load(s.memberships, *own)
        tenants = load(
            s.tenants,
            s.tenants.c.id.in_([m["tenant_id"] for m in memberships.values()]),
            s.tenants.c.status == "active",
        )
        waiting = open_changes(
            conn,
            [f"a:{actor_id}", *(f"t:{m['tenant_id']}" for m in memberships.values())],
        )
        if waiting:
            raise Pending(waiting)
        held = [s.memberships.c.user_id == actor_id, s.memberships.c.status.in_(["active", "suspended"])]
        free = tenant_id is None and conn.scalar(select(s.memberships.c.id).where(*held).limit(1)) is None
        rows = {
            s.actors: load(s.actors, s.actors.c.id == actor_id),
            s.permissions: load(s.permissions),
            s.tenants: tenants,
            s.memberships: {k: m for k, m in memberships.items() if m["tenant_id"] in tenants},
            **{
                table: load(table, table.c.tenant_id.in_(list(tenants)))
                for table in (s.roles, s.role_permissions, s.membership_roles)
            },
        }
    actor = rows[s.actors].get(actor_id)
    if not actor or not actor["is_active"] or not (tenants or free):
        raise Denied
    # Only this actor's memberships were loaded, so other people's assignments are left out.
    rows[s.membership_roles] = {
        k: r for k, r in rows[s.membership_roles].items() if r["membership_id"] in rows[s.memberships]
    }
    granted = access(rows)
    return {
        "actor_id": actor_id,
        "tenants": [
            {
                "tenant_id": m["tenant_id"],
                "name": tenants[m["tenant_id"]]["name"],
                "slug": tenants[m["tenant_id"]]["slug"],
                "logo_url": tenants[m["tenant_id"]]["logo_url"],
                "country": tenants[m["tenant_id"]]["country"],
                "membership_id": key,
                "roles": granted["members"][str(key)]["roles"],
                "permissions": granted["members"][str(key)]["permissions"],
                "subscription": granted["plans"][str(m["tenant_id"])],
                "second_factor_required": not PRIVILEGED.isdisjoint(granted["members"][str(key)]["permissions"]),
            }
            for key, m in sorted(rows[s.memberships].items(), key=lambda item: item[1]["tenant_id"])
        ],
    }


def external_context(engine, issuer, subject, tenant_id, issued_at):
    """The context of one selected tenant, as both APIs consume it."""
    session = external_session(engine, issuer, subject, issued_at, tenant_id)
    (tenant,) = session["tenants"]
    return {
        "actor_id": session["actor_id"],
        **{key: tenant[key] for key in ("tenant_id", "membership_id", "roles", "permissions", "subscription", "second_factor_required")},
    }
