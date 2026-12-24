"""The company of the session and its team, for people of KronIAM. Those of Auth keep the routes of Auth."""

from fastapi import APIRouter, Depends, HTTPException

from app.api.internal.identity import decide
from app.core.config import Settings, get_settings
from app.core.security import CurrentPrincipal, require_critical_permission, require_permission
from app.schemas.company import CompanyUpdate, InvitationCreate, MemberUpdate
from app.services import companies, team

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


@router.get("")
def company(principal: CurrentPrincipal = Depends(reader)):
    return decide(companies.company, principal.tenant_id)


@router.patch("")
def update_company(body: CompanyUpdate, principal: CurrentPrincipal = Depends(owner)):
    changes = body.model_dump(exclude_none=True)
    return decide(companies.update_company, int(principal.user_id), principal.tenant_id, changes)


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
