"""Who works in a company: invitations, members and roles. The rules are those of Auth, plus approval.

An invitation is for the person who proves that its email is theirs. The email is only a condition to
accept: the membership belongs to `(issuer, subject)`.
"""

import hashlib
import secrets
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.crypto import decrypt_value, encrypt_value
from app.core.tenant_resolver import TenantContext
from app.public_models.tenant_runtime import TenantRuntime
from app.services import admin_snapshot as s
from app.services.action_outbox_service import enqueue_outbox_action
from app.services.company_store import Person, Refused, changing, ensure_actor, find_actor, invitation_access, now, people

INVITATION_ACTION = "team.invitation.send"


def invalid():
    return Refused(409, "INVITATION_INVALID", "La invitación ya no es válida. Pide otra a quien administra la empresa.")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def mask(email):
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def roles_of(conn, tenant_id):
    """Code of each role: (identifier, permissions)."""
    codes = dict(conn.execute(select(s.roles.c.id, s.roles.c.code).where(s.roles.c.tenant_id == tenant_id)).all())
    granted = {key: set() for key in codes}
    for role, code in conn.execute(
        select(s.role_permissions.c.role_id, s.permissions.c.code)
        .join(s.permissions, s.permissions.c.id == s.role_permissions.c.permission_id)
        .where(s.role_permissions.c.tenant_id == tenant_id)
    ):
        granted[role].add(code)
    return {code: (key, granted[key]) for key, code in codes.items()}


def held_roles(conn, membership_id):
    return set(conn.scalars(
        select(s.roles.c.code).join(s.membership_roles, s.membership_roles.c.role_id == s.roles.c.id)
        .where(s.membership_roles.c.membership_id == membership_id)
    ))


def require_delegable(conn, tenant_id, actor, roles, *codes):
    """Nobody grants, changes or removes authority above their own. Read inside the change: it may have just gone."""
    member = conn.execute(select(s.memberships.c.id).join(s.actors, s.actors.c.id == s.memberships.c.user_id).where(
        s.memberships.c.tenant_id == tenant_id, s.memberships.c.user_id == actor,
        s.memberships.c.status == "active", s.actors.c.is_active,
    )).scalar()
    own = held_roles(conn, member) if member else set()
    permissions = set().union(*(roles[code][1] for code in own))
    if "members.manage" not in permissions:
        raise Refused(403, "MEMBERS_MANAGE_REQUIRED", "Tu rol no permite administrar el equipo.")
    for code in codes:
        if code not in roles:
            raise Refused(422, "ROLE_NOT_FOUND", "Ese rol no existe en esta empresa.")
        if "TENANT_OWNER" not in own and (code == "TENANT_OWNER" or not roles[code][1] <= permissions):
            raise Refused(403, "ROLE_NOT_DELEGABLE", "No puedes dar ni cambiar un rol con más permisos que el tuyo.")


def active_company(change, tenant_id):
    row = change.row(s.tenants, s.tenants.c.id == tenant_id)
    if not row or row["status"] != "active":
        raise invalid()
    return row


# Members


def members(engine, tenant_id, only=None):
    query = select(
        s.memberships, people.c.email, people.c.email_verified, people.c.display_name
    ).outerjoin(people, people.c.actor_id == s.memberships.c.user_id).where(s.memberships.c.tenant_id == tenant_id)
    if only is not None:
        query = query.where(s.memberships.c.id == only)
    with s.bind(engine).connect() as conn:
        rows = conn.execute(query.order_by(s.memberships.c.id)).mappings().all()
        roles = {}
        for member, code in conn.execute(
            select(s.membership_roles.c.membership_id, s.roles.c.code)
            .join(s.roles, s.roles.c.id == s.membership_roles.c.role_id)
            .where(s.membership_roles.c.tenant_id == tenant_id).order_by(s.roles.c.code)
        ):
            roles.setdefault(member, []).append(code)
        return [{
            "id": row["id"], "tenant": tenant_id, "user": row["user_id"], "user_email": row["email"] or "",
            "email_verified": bool(row["email_verified"]), "display_name": row["display_name"] or "", "avatar_url": "",
            "role_codes": roles.get(row["id"], []), "status": row["status"],
            "joined_at": row["joined_at"], "revoked_at": row["revoked_at"],
        } for row in rows]


def change_member(engine, actor, tenant_id, membership_id, role_codes=None, status=None):
    with s.bind(engine).connect() as conn:
        # A membership never changes hands, so this can be read before holding anything.
        user = conn.scalar(select(s.memberships.c.user_id).where(
            s.memberships.c.id == membership_id, s.memberships.c.tenant_id == tenant_id
        ))
    if user is None:
        raise Refused(404, "MEMBER_NOT_FOUND", "Esa persona no está en el equipo.")
    if user == actor:
        raise Refused(409, "MEMBER_SELF_CHANGE_DENIED", "Otra persona debe cambiar tu acceso.")
    with changing(engine, f"a:{user}", f"t:{tenant_id}") as change:
        conn = change.conn
        row = change.row(s.memberships, s.memberships.c.id == membership_id)
        if row["status"] not in ("active", "suspended"):
            raise Refused(409, "MEMBER_REMOVED", "Esa persona ya no está en el equipo. Envíale otra invitación.")
        roles, before = roles_of(conn, tenant_id), held_roles(conn, membership_id)
        after = before if role_codes is None else set(role_codes)
        require_delegable(conn, tenant_id, actor, roles, *before, *after)
        kept = (status or row["status"]) == "active" and "TENANT_OWNER" in after
        if row["status"] == "active" and "TENANT_OWNER" in before and not kept and not other_owner(conn, tenant_id, membership_id):
            raise Refused(409, "LAST_OWNER_REQUIRED", "La empresa necesita al menos una persona propietaria.")
        if status and status != row["status"]:
            change.set(s.memberships, row, status=status, revoked_at=None if status == "active" else now())
        if after != before:
            set_roles(change, tenant_id, membership_id, [roles[code][0] for code in sorted(after)])
        event = "team.member.removed" if status == "revoked" else "team.member.changed"
        change.record(event, tenant_id, membership_id=membership_id, actor_id=actor)
    return members(engine, tenant_id, membership_id)[0]


def other_owner(conn, tenant_id, membership_id):
    return conn.scalar(
        select(s.memberships.c.id)
        .join(s.actors, s.actors.c.id == s.memberships.c.user_id)
        .join(s.membership_roles, s.membership_roles.c.membership_id == s.memberships.c.id)
        .join(s.roles, s.roles.c.id == s.membership_roles.c.role_id)
        .where(
            s.memberships.c.tenant_id == tenant_id, s.memberships.c.id != membership_id, s.memberships.c.status == "active",
            s.actors.c.is_active, s.roles.c.code == "TENANT_OWNER",
        ).limit(1)
    )


def set_roles(change, tenant_id, membership_id, role_ids):
    change.conn.execute(s.membership_roles.delete().where(s.membership_roles.c.membership_id == membership_id))
    change.add(*((s.membership_roles, {
        "id": change.new_id(), "tenant_id": tenant_id, "role_id": role, "membership_id": membership_id, "created_at": now(),
    }) for role in role_ids))


# Invitations, as who manages the team sees them


def invitations(engine, tenant_id, only=None):
    inviter = people.alias("inviter")
    query = select(
        s.invitations, s.tenants.c.name.label("tenant_name"), inviter.c.email.label("invited_by_email"),
        invitation_access.c.claimed_at, invitation_access.c.email.label("claim_email"),
        invitation_access.c.display_name.label("claim_name"),
    ).join(s.tenants, s.tenants.c.id == s.invitations.c.tenant_id).outerjoin(
        inviter, inviter.c.actor_id == s.invitations.c.invited_by_id
    ).outerjoin(
        invitation_access, invitation_access.c.invitation_id == s.invitations.c.id
    ).where(s.invitations.c.tenant_id == tenant_id)
    if only is not None:
        query = query.where(s.invitations.c.id == only)
    with s.bind(engine).connect() as conn:
        rows = conn.execute(query.order_by(s.invitations.c.id.desc()).limit(200)).mappings().all()
    return [{
        "id": row["id"], "tenant": tenant_id, "tenant_name": row["tenant_name"], "email": row["email"], "role_code": row["role_code"],
        "status": "expired" if row["status"] == "pending" and expired(row) else row["status"],
        "invited_by_email": row["invited_by_email"] or "",
        "expires_at": row["expires_at"], "accepted_at": row["accepted_at"], "rejected_at": row["rejected_at"],
        "created_at": row["created_at"],
        # Someone without a verified email who opened the link and waits for an answer.
        "request": {"email": row["claim_email"], "display_name": row["claim_name"]}
        if row["claimed_at"] and row["status"] == "pending" else None,
    } for row in rows]


def expired(row):
    return datetime.fromisoformat(row["expires_at"]) <= datetime.now(UTC)


def invite(engine, actor, tenant_id, email, role_code, days, public_url):
    """Returns the invitation and its link, which is shown once and also sent by the durable outbox."""
    email, token = email.lower(), secrets.token_urlsafe(32)
    link = f"{public_url.rstrip('/')}/invitation#token={token}"
    with changing(engine, f"t:{tenant_id}") as change:
        conn, company = change.conn, active_company(change, tenant_id)
        require_delegable(conn, tenant_id, actor, roles_of(conn, tenant_id), role_code)
        earlier = conn.execute(select(s.invitations).where(
            s.invitations.c.tenant_id == tenant_id, s.invitations.c.email == email, s.invitations.c.status == "pending"
        ).with_for_update()).mappings().all()
        for row in earlier:
            change.set(s.invitations, dict(row), status="expired")
        key, expires = change.new_id(), datetime.now(UTC) + timedelta(days=days)
        change.add((s.invitations, {
            "id": key, "tenant_id": tenant_id, "email": email, "role_code": role_code, "status": "pending",
            "invited_by_id": actor, "accepted_by_id": None, "expires_at": expires.isoformat(), "accepted_at": None,
            "rejected_at": None, "revoked_at": None, "created_at": now(),
        }))
        conn.execute(invitation_access.insert().values(invitation_id=key, token_hash=digest(token)))
        with change.session() as db:
            runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant_id))
            tenant = TenantContext(
                auth_tenant_id=tenant_id, tenant_slug=runtime.tenant_slug, schema_name=runtime.schema_name,
                tenant_code=runtime.tenant_code, plan=runtime.plan, status=runtime.status,
            )
            enqueue_outbox_action(db, tenant, action_type=INVITATION_ACTION, idempotency_key=f"invitation:{key}", payload={
                "invitation_id": key, "to": email, "company": company["name"], "role": role_code,
                "link": encrypt_value(link), "expires_at": expires.isoformat(),
            })
        change.record("team.invitation.created", tenant_id, invitation_id=key, actor_id=actor)
    return {"invitation": invitations(engine, tenant_id, key)[0], "email_sent": False, "invite_url": link}


def pending(engine, tenant_id, invitation_id):
    """Whoever claimed it, before holding anything: their scope goes first."""
    with s.bind(engine).connect() as conn:
        row = conn.execute(
            select(invitation_access).join(s.invitations, s.invitations.c.id == invitation_access.c.invitation_id).where(
                s.invitations.c.id == invitation_id, s.invitations.c.tenant_id == tenant_id, s.invitations.c.status == "pending"
            )
        ).mappings().one_or_none()
    if row is None:
        raise Refused(404, "INVITATION_NOT_FOUND", "Esa invitación ya no está pendiente.")
    return row


def revoke(engine, actor, tenant_id, invitation_id):
    pending(engine, tenant_id, invitation_id)
    with changing(engine, f"t:{tenant_id}") as change:
        row = open_invitation(change, invitation_id)
        require_delegable(change.conn, tenant_id, actor, roles_of(change.conn, tenant_id), row["role_code"])
        change.set(s.invitations, row, status="revoked", revoked_at=now())
        change.record("team.invitation.revoked", tenant_id, invitation_id=invitation_id, actor_id=actor)
    return invitations(engine, tenant_id, invitation_id)[0]


def approve(engine, actor, tenant_id, invitation_id):
    """Someone who manages the team recognises the person who could not prove the email."""
    claim = pending(engine, tenant_id, invitation_id)
    if not claim["claimed_at"]:
        raise Refused(409, "INVITATION_NOT_CLAIMED", "Nadie ha pedido entrar con esta invitación.")
    person = Person(claim["issuer"], claim["subject"], claim["claimed_at"], claim["email"], False, claim["display_name"])
    with changing(engine, person.scope) as change:
        guest = find_actor(change.conn, person)
        change.hold(*([f"a:{guest}"] if guest else []), f"t:{tenant_id}")
        active_company(change, tenant_id)
        row = open_invitation(change, invitation_id)
        if expired(row):
            raise invalid()
        require_delegable(change.conn, tenant_id, actor, roles_of(change.conn, tenant_id), row["role_code"])
        # Kept as they said it was: approving a person does not verify their email.
        join(change, row, guest or ensure_actor(change, person), actor)
    return invitations(engine, tenant_id, invitation_id)[0]


def open_invitation(change, invitation_id):
    row = change.row(s.invitations, s.invitations.c.id == invitation_id)
    if row["status"] != "pending":
        raise invalid()
    return row


def join(change, invitation, guest, by):
    """With the invitation, the person and the company held. No other membership is read or changed."""
    conn, tenant_id = change.conn, invitation["tenant_id"]
    row = change.row(s.memberships, s.memberships.c.tenant_id == tenant_id, s.memberships.c.user_id == guest)
    if row and row["status"] == "active":
        raise Refused(409, "ALREADY_MEMBER", "Esa persona ya está en el equipo.")
    if row and row["status"] == "suspended":
        raise Refused(403, "MEMBER_SUSPENDED", "El acceso a esta empresa está suspendido.")
    stamp = now()
    if row:
        row = change.set(s.memberships, row, status="active", joined_at=stamp, revoked_at=None, invited_by_id=invitation["invited_by_id"])
    else:
        row = {
            "id": change.new_id(), "tenant_id": tenant_id, "user_id": guest, "status": "active",
            "invited_by_id": invitation["invited_by_id"], "joined_at": stamp, "revoked_at": None,
            "created_at": stamp, "updated_at": stamp,
        }
        change.add((s.memberships, row))
    # Only the role of the invitation, never the ones that a removed member had.
    set_roles(change, tenant_id, row["id"], [roles_of(conn, tenant_id)[invitation["role_code"]][0]])
    change.set(s.invitations, invitation, status="accepted", accepted_at=stamp, accepted_by_id=guest)
    change.record("team.invitation.accepted", tenant_id, invitation_id=invitation["id"], actor_id=by)


# Invitations, as the invited person sees them


def find(engine, token):
    with s.bind(engine).connect() as conn:
        row = conn.execute(
            select(s.invitations, s.tenants.c.name.label("company"), s.tenants.c.status.label("company_status"),
                   invitation_access.c.issuer, invitation_access.c.subject, invitation_access.c.claimed_at)
            .join(invitation_access, invitation_access.c.invitation_id == s.invitations.c.id)
            .join(s.tenants, s.tenants.c.id == s.invitations.c.tenant_id)
            .where(invitation_access.c.token_hash == digest(token))
        ).mappings().one_or_none()
    if row is None or row["status"] != "pending" or row["company_status"] != "active":
        raise invalid()
    if expired(row):
        raise Refused(409, "INVITATION_EXPIRED", "La invitación venció. Pide otra a quien administra la empresa.")
    return row


def standing(row, person):
    """accept, request (no verified email), waiting (already requested), taken or mismatch."""
    if person.email_verified:
        return "accept" if person.email.lower() == row["email"] else "mismatch"
    if not row["claimed_at"]:
        return "request"
    return "waiting" if (row["issuer"], row["subject"]) == (person.issuer, person.subject) else "taken"


def preview(engine, person, token):
    row = find(engine, token)
    return {
        "company": row["company"], "role_code": row["role_code"], "email": mask(row["email"]),
        "expires_at": row["expires_at"], "standing": standing(row, person),
    }


def accept(engine, person, token):
    row = find(engine, token)
    found = standing(row, person)
    if found == "mismatch":
        raise Refused(403, "INVITATION_EMAIL_MISMATCH", "La invitación es para otro correo. Entra con la cuenta que lo usa.")
    if found == "taken":
        raise Refused(409, "INVITATION_TAKEN", "Otra persona ya pidió entrar con esta invitación. Pide una nueva.")
    if found == "waiting":
        return {"tenant_id": None, "standing": "waiting"}
    with changing(engine, person.scope) as change:
        conn = change.conn
        guest = find_actor(conn, person)
        change.hold(*([f"a:{guest}"] if guest else []), f"t:{row['tenant_id']}")
        active_company(change, row["tenant_id"])
        invitation = open_invitation(change, row["id"])
        # Whoever invited must still be able to give that role.
        try:
            require_delegable(conn, row["tenant_id"], invitation["invited_by_id"], roles_of(conn, row["tenant_id"]), row["role_code"])
        except Refused:
            raise invalid() from None
        if found == "request":
            done = conn.execute(invitation_access.update().where(
                invitation_access.c.invitation_id == row["id"], invitation_access.c.claimed_at.is_(None)
            ).values(issuer=person.issuer, subject=person.subject, email=person.email, display_name=person.name, claimed_at=time.time()))
            if not done.rowcount:
                raise Refused(409, "INVITATION_TAKEN", "Otra persona ya pidió entrar con esta invitación. Pide una nueva.")
            change.record("team.invitation.requested", row["tenant_id"], invitation_id=row["id"])
            return {"tenant_id": None, "standing": "waiting"}
        guest = guest or ensure_actor(change, person)
        join(change, invitation, guest, guest)
        return {"tenant_id": row["tenant_id"], "standing": "accepted"}


def reject(engine, person, token):
    row = find(engine, token)
    if standing(row, person) not in ("accept", "waiting"):
        raise Refused(403, "INVITATION_EMAIL_MISMATCH", "La invitación es para otro correo. Entra con la cuenta que lo usa.")
    with changing(engine, f"t:{row['tenant_id']}") as change:
        change.set(s.invitations, open_invitation(change, row["id"]), status="rejected", rejected_at=now())
        change.record("team.invitation.rejected", row["tenant_id"], invitation_id=row["id"])
    return {"standing": "rejected"}


# Mail, from the worker


def invitation_mail(engine, payload):
    """Subject and text, or None when it is no longer worth sending."""
    with s.bind(engine).connect() as conn:
        row = conn.execute(select(s.invitations).where(s.invitations.c.id == payload["invitation_id"])).mappings().one_or_none()
    if row is None or row["status"] != "pending" or expired(row):
        return None
    until = datetime.fromisoformat(payload["expires_at"])
    return f"Te invitaron a {payload['company']} en KronFlow", (
        f"Te invitaron a trabajar en {payload['company']} con KronFlow.\n\n"
        f"Abre este enlace y entra con la cuenta que usa este correo, o crea una:\n{decrypt_value(payload['link'])}\n\n"
        f"El enlace sirve una vez y vence el {until:%d-%m-%Y a las %H:%M} UTC. Si no esperabas esta invitación, ignora el mensaje."
    )
