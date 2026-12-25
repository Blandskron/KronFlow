"""What KronFlow keeps of a person of KronIAM: their profile, their copy and their removal.

The name, the email, the password and the second factor belong to KronIAM and are changed there.
"""

import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.internal import product_privacy as privacy
from app.core.security import RECENT_SECOND_FACTOR_SECONDS
from app.public_models.landing_message import LandingMessage
from app.public_models.product_privacy import ProductErasure, ProductProfile
from app.public_models.system_event import SystemEvent
from app.services import admin_snapshot as s
from app.services import product_media, team
from app.services.company_store import Refused, changing, find_actor, installation, invitation_access, now, people
from app.services.identity_authority import links

PREFERENCES = {"phone": "", "timezone": "America/Santiago", "locale": "es-CL"}
EVENT_DAYS = 365


def profile(engine, actor):
    with s.bind(engine).connect() as conn, Session(bind=conn) as db:
        person = conn.execute(select(people).where(people.c.actor_id == actor)).mappings().one_or_none() or {}
        row = db.get(ProductProfile, actor)
        return {
            "display_name": person.get("display_name", ""), "email": person.get("email", ""),
            "email_verified": bool(person.get("email_verified")),
            "avatar_url": product_media.address(db, "avatar", actor),
            **{key: getattr(row, key) if row else default for key, default in PREFERENCES.items()},
        }


def update_profile(engine, actor, changes):
    with Session(engine) as db, db.begin():
        row = db.get(ProductProfile, actor)
        fields = changes if row else {"display_name": "", **PREFERENCES, **changes}
        try:
            privacy.execute(db, "write", {"user_id": actor, "revision": row.revision if row else 0, "fields": fields})
        except HTTPException:
            raise Refused(409, "PROFILE_CHANGED", "Tu perfil cambió en otra pestaña. Recarga la página.") from None
    return profile(engine, actor)


def set_avatar(engine, actor, content=None):
    with Session(engine) as db, db.begin():
        if db.get(ProductErasure, actor):
            raise Refused(409, "PROFILE_ERASED", "Tus datos en KronFlow se eliminaron.")
        product_media.replace(db, "avatar", actor, content)
    return profile(engine, actor)


def contact_messages(person):
    """Those that they sent from the public site. Only with proof that the address is theirs."""
    return func.lower(LandingMessage.email) == person.email.lower() if person.email_verified and person.email else None


def export(engine, person):
    """Everything of this person that does not belong to a company."""
    result = {
        "exported_at": now(), "profile": None, "companies": [], "invitations": [], "activity": [], "contact_messages": [],
        "identity_provider": {
            "issuer": person.issuer,
            "notice": "Tu cuenta, tus sesiones y tus factores están en KronIAM. Pide allí tu copia, en la página de tu cuenta.",
        },
    }
    with s.bind(engine).connect() as conn, Session(bind=conn) as db:
        sent = contact_messages(person)
        if sent is not None:
            result["contact_messages"] = [
                {"id": row.id, "name": row.name, "email": row.email, "company": row.company, "phone": row.phone,
                 "message": row.message, "created_at": row.created_at}
                for row in db.scalars(select(LandingMessage).where(sent).order_by(LandingMessage.id))
            ]
        actor = find_actor(conn, person)
        if actor is None:
            return result
        for row in conn.execute(
            select(s.memberships, s.tenants.c.name).join(s.tenants, s.tenants.c.id == s.memberships.c.tenant_id)
            .where(s.memberships.c.user_id == actor).order_by(s.memberships.c.id)
        ).mappings():
            result["companies"].append({
                "id": row["tenant_id"], "name": row["name"], "status": row["status"], "joined_at": row["joined_at"],
                "revoked_at": row["revoked_at"], "roles": sorted(team.held_roles(conn, row["id"])),
            })
        for row in conn.execute(
            select(s.invitations, s.tenants.c.name).join(s.tenants, s.tenants.c.id == s.invitations.c.tenant_id)
            .where(s.invitations.c.accepted_by_id == actor).order_by(s.invitations.c.id)
        ).mappings():
            result["invitations"].append({
                "company": row["name"], "email": row["email"], "role_code": row["role_code"], "accepted_at": row["accepted_at"],
            })
        since = datetime.now(UTC) - timedelta(days=EVENT_DAYS)
        for row in db.scalars(
            select(SystemEvent).where(SystemEvent.payload["actor_id"].astext == str(actor), SystemEvent.created_at >= since)
            .order_by(SystemEvent.id.desc()).limit(1000)
        ):
            result["activity"].append({"event": row.event_type, "company_id": row.auth_tenant_id, "created_at": row.created_at})
    result["profile"] = profile(engine, actor)
    return result


def scrub(change, actor):
    """Repeatable: after restoring an old copy it runs again (see `reapply`)."""
    conn = change.conn
    row = change.row(s.actors, s.actors.c.id == actor)
    if row and row["is_active"]:
        change.set(s.actors, row, is_active=False)
    for member in conn.execute(select(s.memberships).where(
        s.memberships.c.user_id == actor, s.memberships.c.status.in_(["active", "suspended"])
    )).mappings().all():
        change.set(s.memberships, dict(member), status="revoked", revoked_at=now())
    link = conn.execute(select(links).where(links.c.actor_id == actor)).mappings().one_or_none()
    if link and link["subject"]:
        conn.execute(invitation_access.update().where(
            invitation_access.c.issuer == link["issuer"], invitation_access.c.subject == link["subject"]
        ).values(issuer=None, subject=None, email=None, display_name=None, claimed_at=None))
        # Whoever comes back later is someone new: no old session or company returns.
        conn.execute(links.update().where(links.c.actor_id == actor).values(
            issuer=None, subject=None, state="blocked", generation=link["generation"] + 1, cut_at=time.time(),
        ))
    conn.execute(people.update().where(people.c.actor_id == actor).values(email="", email_verified=False, display_name=""))
    conn.execute(s.invitations.update().where(s.invitations.c.accepted_by_id == actor).values(email=""))
    with change.session() as db:
        privacy.erase(db, actor)
        product_media.replace(db, "avatar", actor)


def companies_of(conn, actor):
    return list(conn.scalars(select(s.memberships.c.tenant_id).where(
        s.memberships.c.user_id == actor, s.memberships.c.status.in_(["active", "suspended"])
    ).order_by(s.memberships.c.tenant_id)))


def erase(engine, person, second_factor_at):
    """Their data in KronFlow, never their account of KronIAM nor the records of a company."""
    if second_factor_at is not None and time.time() - second_factor_at > RECENT_SECOND_FACTOR_SECONDS:
        raise Refused(403, "RECENT_SECOND_FACTOR_REQUIRED", "Identifícate de nuevo con tu segundo factor.")
    with changing(engine, person.scope) as change:
        conn, sent = change.conn, contact_messages(person)
        if sent is not None:
            with change.session() as db:
                db.execute(delete(LandingMessage).where(sent))
        actor = find_actor(conn, person)
        mine = (installation.c.issuer == person.issuer) & (installation.c.subject == person.subject)
        if conn.scalar(select(installation.c.id).where(mine)) is not None:
            if conn.scalar(select(func.count()).select_from(installation)) == 1:
                raise Refused(409, "LAST_ADMINISTRATOR", "Eres la única persona que administra esta instalación. Designa antes a otra.")
            conn.execute(installation.delete().where(mine))
        if actor is None:
            return {"erased": True}
        change.hold(f"a:{actor}")
        tenants = companies_of(conn, actor)
        change.hold(*(f"t:{tenant}" for tenant in tenants))
        for tenant in tenants:
            member = change.row(s.memberships, s.memberships.c.tenant_id == tenant, s.memberships.c.user_id == actor)
            active = conn.scalar(select(s.tenants.c.status).where(s.tenants.c.id == tenant)) == "active"
            owner = member["status"] == "active" and "TENANT_OWNER" in team.held_roles(conn, member["id"])
            if active and owner and not team.other_owner(conn, tenant, member["id"]):
                raise Refused(409, "LAST_OWNER_REQUIRED", "Eres la única persona propietaria de una empresa. Nombra antes a otra o pide cerrarla.")
        scrub(change, actor)
        for tenant in tenants:
            change.record("team.member.erased", tenant, actor_id=actor)
        return {"erased": True}


def reapply(engine):
    """After restoring a copy: whoever asked to be removed does not come back. Returns how many had."""
    with s.bind(engine).connect() as conn, Session(bind=conn) as db:
        returned = list(conn.scalars(select(s.actors.c.id).where(
            s.actors.c.id.in_(list(db.scalars(select(ProductErasure.user_id)))),
            or_(s.actors.c.is_active, s.actors.c.id.in_(select(people.c.actor_id).where(people.c.email != ""))),
        )))
    for actor in returned:
        with changing(engine, f"a:{actor}") as change:
            change.hold(*(f"t:{tenant}" for tenant in companies_of(change.conn, actor)))
            scrub(change, actor)
    return len(returned)
