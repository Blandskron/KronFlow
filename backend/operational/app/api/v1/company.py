"""The company of the session and its team, for people of KronIAM. Those of Auth keep the routes of Auth."""

from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.internal.identity import decide
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import CurrentPrincipal, require_critical_permission, require_permission
from app.schemas.company import CompanyUpdate, InvitationCreate, MemberUpdate
from app.services import companies, platform_admin, product_media, team, tenant_lifecycle, whatsapp_session
from app.services.company_store import Refused
from app.services.tenant_provisioning_service import create_system_event

router = APIRouter(prefix="/api/v1/company", tags=["Company"])


def of_the_product(dependency):
    """Both issuers have companies, and each one is written only by its owner."""

    def check(principal: CurrentPrincipal = Depends(dependency), settings: Settings = Depends(get_settings)) -> CurrentPrincipal:
        if not settings.external_identity_enabled or principal.raw_claims.get("iss") != settings.external_identity_issuer:
            raise HTTPException(403, {"code": "EXTERNAL_IDENTITY_REQUIRED", "message": "Esta empresa se administra con su cuenta anterior."})
        return principal

    return check


reader = of_the_product(require_permission("tenants.read"))
owner = of_the_product(require_permission("tenants.manage"))
viewer = of_the_product(require_permission("members.manage"))
# Giving, changing or taking away access needs a recent second factor.
manager = of_the_product(require_critical_permission("members.manage"))
auditor = of_the_product(require_permission("audit.read"))
connector = of_the_product(require_permission("whatsapp.connect"))
# The previous key stops working at once, in every channel that uses it.
key_holder = of_the_product(require_critical_permission("tenants.manage"))


def picture(image: UploadFile, kind: str) -> bytes:
    """One byte more than allowed is enough to refuse it."""
    try:
        return product_media.encode(image.file.read(product_media.MAX_BYTES + 1), image.content_type, kind)
    except Refused as refused:
        raise HTTPException(refused.status, {"code": refused.code, "message": refused.message}) from None


@router.get("")
def company(principal: CurrentPrincipal = Depends(reader)):
    return decide(companies.company, principal.tenant_id)


@router.patch("")
def update_company(body: CompanyUpdate, principal: CurrentPrincipal = Depends(owner)):
    changes = body.model_dump(exclude_none=True)
    return decide(companies.update_company, int(principal.user_id), principal.tenant_id, changes)


@router.put("/logo")
def set_logo(image: UploadFile, principal: CurrentPrincipal = Depends(owner)):
    return decide(companies.set_logo, int(principal.user_id), principal.tenant_id, picture(image, "logo"))


@router.delete("/logo")
def remove_logo(principal: CurrentPrincipal = Depends(owner)):
    return decide(companies.set_logo, int(principal.user_id), principal.tenant_id)


@router.get("/audit")
def audit(before: int | None = None, principal: CurrentPrincipal = Depends(auditor)):
    return decide(platform_admin.events, principal.tenant_id, before, True)


# Where the company works: its identifier for the channels, its key and its WhatsApp.


@router.get("/workspace")
def workspace(principal: CurrentPrincipal = Depends(reader), db: Session = Depends(get_db)):
    runtime = tenant_lifecycle.runtime_for(db, principal.tenant_id)
    if runtime is None:
        raise HTTPException(404, {"code": "WORKSPACE_NOT_FOUND", "message": "La empresa todavía no tiene espacio de trabajo."})
    return {key: getattr(runtime, key) for key in ("tenant_code", "status", "plan", "provisioned_at")}


@router.post("/ingest-key")
def rotate_ingest_key(
    response: Response, principal: CurrentPrincipal = Depends(key_holder), db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings), idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    """The new key is shown once. Repeating the same request never changes it again."""
    response.headers["Cache-Control"] = "no-store"
    made = tenant_lifecycle.submit(
        db, settings, principal.tenant_id, idempotency_key or str(uuid4()), tenant_lifecycle.Command(operation="rotate")
    )
    create_system_event(db, "company.key.rotated", principal.tenant_id, None, {"company_id": principal.tenant_id, "actor_id": int(principal.user_id)})
    db.commit()
    return made


def whatsapp(operation, response, principal, db, settings, key=None):
    response.headers["Cache-Control"] = "no-store"
    try:
        return whatsapp_session.session(db, settings, principal.tenant_id, operation, key or str(uuid4()))
    except Refused as refused:
        raise HTTPException(refused.status, {"code": refused.code, "message": refused.message}) from None


@router.get("/whatsapp")
def read_whatsapp(
    response: Response, principal: CurrentPrincipal = Depends(connector), db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return whatsapp("read", response, principal, db, settings)


@router.post("/whatsapp")
def start_whatsapp(
    response: Response, principal: CurrentPrincipal = Depends(connector), db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings), idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return whatsapp("start", response, principal, db, settings, idempotency_key)


@router.delete("/whatsapp")
def stop_whatsapp(
    response: Response, principal: CurrentPrincipal = Depends(connector), db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings), idempotency_key: str | None = Header(default=None, min_length=1, max_length=200),
):
    return whatsapp("stop", response, principal, db, settings, idempotency_key)


@router.get("/members")
def members(principal: CurrentPrincipal = Depends(viewer)):
    return decide(team.members, principal.tenant_id)


@router.patch("/members/{membership_id}")
def change_member(membership_id: int, body: MemberUpdate, principal: CurrentPrincipal = Depends(manager)):
    return decide(team.change_member, int(principal.user_id), principal.tenant_id, membership_id, body.role_codes, body.status)


@router.delete("/members/{membership_id}")
def remove_member(membership_id: int, principal: CurrentPrincipal = Depends(manager)):
    return decide(team.change_member, int(principal.user_id), principal.tenant_id, membership_id, None, "revoked")


@router.get("/invitations")
def invitations(principal: CurrentPrincipal = Depends(viewer)):
    return decide(team.invitations, principal.tenant_id)


@router.post("/invitations", status_code=201)
def invite(body: InvitationCreate, principal: CurrentPrincipal = Depends(manager), settings: Settings = Depends(get_settings)):
    if not settings.app_public_url:
        raise HTTPException(503, {"code": "INVITATIONS_UNAVAILABLE", "message": "Falta la dirección pública del CRM."})
    return decide(
        team.invite, int(principal.user_id), principal.tenant_id, body.email, body.role_code, body.expires_in_days, settings.app_public_url
    )


@router.post("/invitations/{invitation_id}/approve")
def approve(invitation_id: int, principal: CurrentPrincipal = Depends(manager)):
    return decide(team.approve, int(principal.user_id), principal.tenant_id, invitation_id)


@router.post("/invitations/{invitation_id}/revoke")
def revoke(invitation_id: int, principal: CurrentPrincipal = Depends(manager)):
    return decide(team.revoke, int(principal.user_id), principal.tenant_id, invitation_id)
