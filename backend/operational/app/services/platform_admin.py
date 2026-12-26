"""The administration of the installation: companies, their plans, the public messages and the record.

It is a role of KronFlow, not of KronIAM, and it asks for a second factor. It never opens the data of a company.
"""

import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.security import RECENT_SECOND_FACTOR_SECONDS
from app.public_models.landing_message import LandingMessage
from app.public_models.product_privacy import ProductAudit
from app.public_models.system_event import SystemEvent
from app.public_models.tenant_runtime import TenantRuntime
from app.services import admin_snapshot as s
from app.services import landing_messages, product_media, tenant_lifecycle
from app.services.company_store import Refused, changing, find_actor, installation, invitation_access, is_administrator, people
from app.services.identity_authority import Denied, links
from app.services.tenant_provisioning_service import create_system_event

PAGE = 50
# Time to change one's mind before a company can be destroyed.
PURGE_WAIT_DAYS = 30
RECORDED = ("company.", "team.", "platform.", "tenant.")
# "tenant." keeps the certificates of destruction, and other modules keep their evidence with other names.
FORGOTTEN = ("company.", "team.", "platform.")
ALLOWED = {
    "active": {"suspended"},
    "suspended": {"active", "pending_purge"},
    "pending_purge": {"suspended"},
}


def authorize(engine, person, second_factor_at, critical):
    """Returns their actor, or None if they have no company. Reading needs a second factor; changing, a recent one."""
    if not is_administrator(engine, person.issuer, person.subject):
        raise Denied
    if second_factor_at is None:
        raise Refused(403, "SECOND_FACTOR_REQUIRED", "La administración necesita un segundo factor.")
    if critical and time.time() - second_factor_at > RECENT_SECOND_FACTOR_SECONDS:
        raise Refused(403, "RECENT_SECOND_FACTOR_REQUIRED", "Identifícate de nuevo con tu segundo factor.")
    with s.bind(engine).connect() as conn:
        return find_actor(conn, person)


def named(prefixes):
    return or_(*(SystemEvent.event_type.startswith(prefix, autoescape=True) for prefix in prefixes))


# Companies


def companies(engine, settings, by, search="", before=None):
    """Who pays and in what state, never what they keep."""
    count = select(func.count()).select_from(s.memberships).where(
        s.memberships.c.tenant_id == s.tenants.c.id, s.memberships.c.status == "active"
    ).scalar_subquery()
    query = select(s.tenants, count.label("people")).order_by(s.tenants.c.id.desc()).limit(PAGE + 1)
    if before:
        query = query.where(s.tenants.c.id < before)
    if search:
        query = query.where(or_(*(column.icontains(search, autoescape=True) for column in (s.tenants.c.name, s.tenants.c.slug))))
    with s.bind(engine).connect() as conn, Session(bind=conn) as db:
        rows = conn.execute(query).mappings().all()
        runtimes = dict(db.execute(select(TenantRuntime.auth_tenant_id, TenantRuntime.status).where(
            TenantRuntime.auth_tenant_id.in_([row["id"] for row in rows])
        )).all())
    fields = ("id", "name", "slug", "country", "status", "plan", "subscription_status", "created_at", "purge_after", "people")
    return {
        "items": [{**{key: row[key] for key in fields}, "workspace": runtimes.get(row["id"], "missing")} for row in rows[:PAGE]],
        "more": len(rows) > PAGE,
    }


def held(change, tenant_id):
    row = change.row(s.tenants, s.tenants.c.id == tenant_id)
    if row is None:
        raise Refused(404, "COMPANY_NOT_FOUND", "No existe esa empresa.")
    return row


def runtime_command(change, settings, tenant_id, operation, **fields):
    """In the same transaction. The connection of WhatsApp follows from the worker."""
    try:
        with change.session() as db:
            if tenant_lifecycle.runtime_for(db, tenant_id):
                tenant_lifecycle.submit(db, settings, tenant_id, change.id, tenant_lifecycle.Command(operation=operation, **fields))
    except HTTPException as error:
        if error.status_code == 409:
            raise Refused(409, "COMPANY_BUSY", "La empresa todavía está cerrando su conexión de WhatsApp. Reintenta en unos segundos.") from None
        raise


def change_plan(engine, settings, by, tenant_id, plan):
    with changing(engine, f"t:{tenant_id}") as change:
        row = held(change, tenant_id)
        if row["status"] != "active":
            raise Refused(409, "COMPANY_NOT_ACTIVE", "Activa la empresa antes de cambiar su plan.")
        status = "free" if plan == "free" else "active"
        if (row["plan"], row["subscription_status"]) != (plan, status):
            row = change.set(s.tenants, row, plan=plan, subscription_status=status)
            with change.session() as db:
                runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant_id).with_for_update())
                runtime.plan = plan
            change.record("company.plan.changed", tenant_id, company_id=tenant_id, actor_id=by)
        return {"tenant_id": tenant_id, "plan": row["plan"], "status": row["subscription_status"]}


def change_status(engine, settings, by, tenant_id, status):
    """Suspending cuts every session of the company at once. `pending_purge` starts the wait before a purge."""
    with changing(engine, f"t:{tenant_id}") as change:
        row = held(change, tenant_id)
        if row["status"] != status:
            if status not in ALLOWED.get(row["status"], ()):
                raise Refused(409, "COMPANY_STATUS", "Suspende antes la empresa.")
            start = datetime.now(UTC)
            waiting = status == "pending_purge"
            row = change.set(
                s.tenants, row, status=status, pending_purge_at=start.isoformat() if waiting else None,
                purge_after=(start + timedelta(days=PURGE_WAIT_DAYS)).isoformat() if waiting else None,
            )
            if not waiting:
                runtime_command(change, settings, tenant_id, "activate" if status == "active" else "suspend")
            change.record("company.status.changed", tenant_id, company_id=tenant_id, actor_id=by, status=status)
        return {"tenant_id": tenant_id, "status": row["status"], "purge_after": row["purge_after"]}


def purge(engine, settings, by, tenant_id, slug):
    """Destroys the data of a company. Only after the wait, and writing its address again."""
    with changing(engine, f"t:{tenant_id}") as change:
        row, conn = held(change, tenant_id), change.conn
        if row["status"] != "pending_purge" or datetime.fromisoformat(row["purge_after"]) > datetime.now(UTC):
            raise Refused(409, "PURGE_TOO_SOON", "Todavía no se puede eliminar: falta programarlo o que termine la espera.")
        if slug != row["slug"]:
            raise Refused(422, "PURGE_NOT_CONFIRMED", "Escribe la dirección de la empresa para confirmar.")
        runtime_command(change, settings, tenant_id, "purge", pending_purge_at=row["pending_purge_at"], purge_after=row["purge_after"])
        conn.execute(invitation_access.delete().where(invitation_access.c.invitation_id.in_(
            select(s.invitations.c.id).where(s.invitations.c.tenant_id == tenant_id)
        )))
        for table in (s.membership_roles, s.role_permissions, s.invitations, s.memberships, s.roles):
            conn.execute(table.delete().where(table.c.tenant_id == tenant_id))
        conn.execute(s.tenants.delete().where(s.tenants.c.id == tenant_id))
        with change.session() as db:
            product_media.replace(db, "logo", tenant_id)
            db.execute(delete(ProductAudit).where(ProductAudit.tenant_id == tenant_id))
        change.record("company.purged", tenant_id, company_id=tenant_id, actor_id=by)
        return {"tenant_id": tenant_id, "purged": True}


# Messages of the public site


def messages(engine, settings, by, status=None, before=None):
    query = select(LandingMessage).order_by(LandingMessage.created_at.desc(), LandingMessage.id.desc()).limit(PAGE + 1)
    if status:
        query = query.where(LandingMessage.status == status)
    if before:
        query = query.where(LandingMessage.created_at < before)
    with Session(engine) as db:
        rows = db.scalars(query).all()
        return {
            # Text: the identifier does not fit in a number of the browser in every case.
            "items": [{**{key: getattr(row, key) for key in landing_messages.EXPORT}, "id": str(row.id), "delivery": row.delivery} for row in rows[:PAGE]],
            "more": len(rows) > PAGE,
        }


def review_message(engine, settings, by, message_id, status):
    with Session(engine) as db, db.begin():
        row = db.get(LandingMessage, int(message_id), with_for_update=True)
        if row is None:
            raise Refused(404, "MESSAGE_NOT_FOUND", "Ese mensaje ya no existe.")
        row.status = status
        create_system_event(db, "platform.contact.reviewed", payload={"actor_id": by, "message_id": message_id, "status": status})
        return {"id": message_id, "status": status}


def contact_data(engine, settings, by, email, erase=False):
    """Someone without an account asks for their data, or for their removal. The address is not recorded."""
    with Session(engine) as db, db.begin():
        found = landing_messages.execute(db, "erase" if erase else "export", {"email": email}, settings)
        create_system_event(db, f"platform.contact.{'erased' if erase else 'exported'}", payload={
            "actor_id": by, "messages": found["deleted"] if erase else found["count"],
        })
        return found


# Record


def events(engine, tenant_id=None, before=None, of_the_company=False):
    """`of_the_company` is what its own people see: who administers the installation has no name there."""
    query = select(SystemEvent).where(named(FORGOTTEN if of_the_company else RECORDED)).order_by(SystemEvent.id.desc()).limit(PAGE + 1)
    if tenant_id is not None:
        query = query.where(SystemEvent.auth_tenant_id == tenant_id)
    if before:
        query = query.where(SystemEvent.id < before)
    with s.bind(engine).connect() as conn, Session(bind=conn) as db:
        rows = db.scalars(query).all()
        actors = {row.payload.get("actor_id") for row in rows if isinstance(row.payload.get("actor_id"), int)}
        known = select(people).where(people.c.actor_id.in_(actors))
        if of_the_company:
            known = known.where(people.c.actor_id.in_(select(s.memberships.c.user_id).where(s.memberships.c.tenant_id == tenant_id)))
        names = {row.actor_id: row.display_name or row.email for row in conn.execute(known)}
        hidden = {"actor_id", "_correlation_id", "certificate", "schema_name", "error"}
        return {
            "items": [{
                "id": row.id, "event": row.event_type, "company_id": row.auth_tenant_id, "created_at": row.created_at,
                "actor_id": row.payload.get("actor_id"), "actor": names.get(row.payload.get("actor_id"), ""),
                "details": {key: value for key, value in row.payload.items() if key not in hidden},
            } for row in rows[:PAGE]],
            "more": len(rows) > PAGE,
        }


def audit(engine, settings, by, tenant_id=None, before=None):
    return events(engine, tenant_id, before)


# Who administers. Only from the server: see scripts/installation_admin.py


def administrators(engine):
    query = select(installation, people.c.email, people.c.email_verified).outerjoin(
        links, (links.c.issuer == installation.c.issuer) & (links.c.subject == installation.c.subject)
    ).outerjoin(people, people.c.actor_id == links.c.actor_id).order_by(installation.c.id)
    with s.bind(engine).connect() as conn:
        return [dict(row) for row in conn.execute(query).mappings()]


def designate(engine, email, revoke=False):
    """By an address that someone already used to enter. Whoever controls the server answers for it."""
    with changing(engine, "installation") as change:
        conn = change.conn
        found = conn.execute(
            select(links.c.actor_id, links.c.issuer, links.c.subject).join(people, people.c.actor_id == links.c.actor_id)
            .where(func.lower(people.c.email) == email.strip().lower(), links.c.state == "external")
        ).mappings().all()
        if len(found) != 1:
            raise ValueError("Nobody entered with that email" if not found else "Several people entered with that email")
        mine = (installation.c.issuer == found[0]["issuer"]) & (installation.c.subject == found[0]["subject"])
        held_id = conn.scalar(select(installation.c.id).where(mine))
        if revoke == (held_id is None):
            return False
        if revoke:
            if conn.scalar(select(func.count()).select_from(installation)) == 1:
                raise ValueError("Designate another administrator first")
            conn.execute(installation.delete().where(mine))
        else:
            following = (conn.scalar(select(func.max(installation.c.id))) or 0) + 1
            conn.execute(installation.insert().values(
                id=following, issuer=found[0]["issuer"], subject=found[0]["subject"], claimed_at=time.time(),
            ))
        with change.session() as db:
            create_system_event(db, f"platform.administrator.{'revoked' if revoke else 'designated'}", payload={
                "administrator_id": found[0]["actor_id"], "from": "server",
            })
        return True


def forget_old_records(db, settings):
    """Hourly, from the worker: the periods of compliance/data_inventory.yaml."""
    limit = datetime.now(UTC)
    contact = landing_messages.execute(db, "retain", {"before": (limit - timedelta(days=settings.contact_retention_days)).isoformat()}, settings)
    year = limit - timedelta(days=365)
    audits = db.execute(delete(ProductAudit).where(ProductAudit.created_at < year)).rowcount
    old = db.execute(delete(SystemEvent).where(named(FORGOTTEN), SystemEvent.created_at < year)).rowcount
    return {"contact": contact["deleted"], "audit": audits + old}
