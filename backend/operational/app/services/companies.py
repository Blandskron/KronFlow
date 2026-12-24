"""Create a company, change its data and its plan. An account is of KronIAM; a company, of KronFlow."""

import time

from sqlalchemy import select

from app.core.security import RECENT_SECOND_FACTOR_SECONDS
from app.public_models.tenant_runtime import TenantRuntime
from app.schemas.tenant import TenantProvisionRequest
from app.services import admin_snapshot as s
from app.services.company_store import ROLES, Refused, changing, ensure_actor, is_administrator, now, slugify
from app.services.identity_authority import Denied
from app.services.tenant_provisioning_service import provision_tenant

# Whoever leaves one can create another, but not without end.
MAX_CREATED = 3
FIELDS = (
    "id", "slug", "name", "legal_name", "tax_id", "logo_url", "country", "privacy_jurisdiction", "dpo_contact_email",
    "privacy_policy_url", "status", "plan", "subscription_status",
)


def create_company(engine, person, data):
    """Everything or nothing: company, roles, owner and its schema. Repeating it returns the same one."""
    with changing(engine, person.scope) as change:
        conn, actor = change.conn, ensure_actor(change, person)
        held = {
            row.tenant_id: row.status
            for row in conn.execute(select(s.memberships).where(
                s.memberships.c.user_id == actor, s.memberships.c.status.in_(["active", "suspended"])
            ))
        }
        created = set(conn.scalars(select(s.tenants.c.id).where(s.tenants.c.created_by_id == actor)))
        own = min((key for key, status in held.items() if status == "active" and key in created), default=None)
        if own is not None:
            return {"tenant_id": own, "created": False}
        if "active" in held.values():
            raise Refused(409, "COMPANY_ALREADY_EXISTS", "Ya perteneces a una empresa.")
        if held:
            raise Denied
        if len(created) >= MAX_CREATED:
            raise Refused(409, "COMPANY_LIMIT", "Llegaste al máximo de empresas que puede crear una persona.")

        base = slugify(data.name)[:110] or "empresa"
        # Two companies with the same name, one after the other.
        change.hold(f"s:{base[:30]}")
        slug, suffix = base, 1
        while conn.scalar(select(s.tenants.c.id).where(s.tenants.c.slug == slug)) is not None:
            suffix += 1
            slug = f"{base}-{suffix}"
        tenant, member, stamp = change.new_id(), change.new_id(), now()
        roles = {code: change.new_id() for code in ROLES}
        permissions = dict(conn.execute(select(s.permissions.c.code, s.permissions.c.id)).all())
        times = {"created_at": stamp, "updated_at": stamp}
        change.add(
            (s.tenants, {
                "id": tenant, "slug": slug, "name": data.name, "legal_name": data.legal_name or data.name,
                "tax_id": data.tax_id, "logo_url": "", "country": data.country, "privacy_jurisdiction": "CL",
                "dpo_contact_email": "", "privacy_policy_url": "", "status": "active", "plan": "free",
                "subscription_status": "free", "subscription_provider": "", "subscription_external_id": "",
                "subscription_current_period_end": None, "pending_purge_at": None, "purge_after": None,
                "created_by_id": actor, **times,
            }),
            (s.memberships, {
                "id": member, "tenant_id": tenant, "user_id": actor, "status": "active", "invited_by_id": None,
                "joined_at": stamp, "revoked_at": None, **times,
            }),
            *((s.roles, {
                "id": key, "tenant_id": tenant, "code": code, "name": code.replace("_", " ").title(),
                "description": "", "is_system": True, **times,
            }) for code, key in roles.items()),
            *((s.role_permissions, {
                "id": change.new_id(), "tenant_id": tenant, "role_id": roles[code],
                "permission_id": permissions[permission], "created_at": stamp,
            }) for code, granted in ROLES.items() for permission in granted),
            (s.membership_roles, {
                "id": change.new_id(), "tenant_id": tenant, "role_id": roles["TENANT_OWNER"], "membership_id": member,
                "created_at": stamp,
            }),
        )
        with change.session() as db:
            provision_tenant(db, TenantProvisionRequest(auth_tenant_id=tenant, tenant_slug=slug, tenant_name=data.name, plan="free"))
        change.record("company.created", tenant, company_id=tenant, actor_id=actor)
        return {"tenant_id": tenant, "created": True}


def company(engine, tenant_id):
    with s.bind(engine).connect() as conn:
        row = conn.execute(select(s.tenants).where(s.tenants.c.id == tenant_id)).mappings().one()
        return {key: row[key] for key in FIELDS}


def update_company(engine, actor, tenant_id, changes):
    with changing(engine, f"t:{tenant_id}") as change:
        row = change.row(s.tenants, s.tenants.c.id == tenant_id)
        if {key: row[key] for key in changes} != changes:
            row = change.set(s.tenants, row, **changes)
            change.record("company.updated", tenant_id, company_id=tenant_id, actor_id=actor)
        return {key: row[key] for key in FIELDS}


def change_plan(engine, person, second_factor_at, tenant_id, plan):
    """Only the administrator of the installation, with a recent second factor. It never gives access to the data."""
    if not is_administrator(engine, person.issuer, person.subject):
        raise Denied
    if second_factor_at is None or time.time() - second_factor_at > RECENT_SECOND_FACTOR_SECONDS:
        raise Refused(403, "RECENT_SECOND_FACTOR_REQUIRED", "Identifícate de nuevo con tu segundo factor.")
    with changing(engine, f"t:{tenant_id}") as change:
        row = change.row(s.tenants, s.tenants.c.id == tenant_id)
        if row is None:
            raise Refused(404, "COMPANY_NOT_FOUND", "No existe esa empresa.")
        if row["status"] != "active":
            raise Refused(409, "COMPANY_NOT_ACTIVE", "Activa la empresa antes de cambiar su plan.")
        if (row["plan"], row["subscription_status"]) != (plan, "active"):
            row = change.set(s.tenants, row, plan=plan, subscription_status="active")
            with change.session() as db:
                runtime = db.scalar(select(TenantRuntime).where(TenantRuntime.auth_tenant_id == tenant_id).with_for_update())
                runtime.plan = plan
            change.record("company.plan.changed", tenant_id, company_id=tenant_id)
        return {"tenant_id": tenant_id, "plan": row["plan"], "status": row["subscription_status"]}
