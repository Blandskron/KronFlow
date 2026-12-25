"""Who a person of KronIAM is in KronFlow, for the session backend and for the other API."""

from functools import lru_cache, partial

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import engine, get_db
from app.core.security import internal_caller
from app.schemas.company import (
    CompanySearch, ContactPerson, EventSearch, ExternalPerson, Invited, MessageReview, MessageSearch, NewCompany, NewPlan,
    NewStatus, PlatformCall, ProvenPerson, Purge,
)
from app.schemas.identity import AuthAuthority, ExternalSession, ExternalSubject
from app.services import account, companies, platform_admin, team
from app.services import identity_authority as identity
from app.services import tenant_lifecycle
from app.services.admin_migrations import migrate
from app.services.company_store import Person, Refused, session_of, signed_in
from app.services.identity_authority import Denied

router = APIRouter(prefix="/internal/identity/v1", tags=["Internal Identity"])


@lru_cache
def store():
    """Created on the first question, so an installation without KronIAM never gets it. A failure is not remembered."""
    migrate(engine)
    return engine


def decide(operation, *args):
    try:
        return operation(store(), *args)
    except Refused as refused:
        raise HTTPException(refused.status, {"code": refused.code, "message": refused.message}) from None
    except Denied:
        raise HTTPException(403, {"code": "IDENTITY_DENIED", "message": "Tu cuenta no tiene permiso para esto."}) from None
    except (KeyError, ValueError, SQLAlchemyError):
        raise HTTPException(503, "Identity context unavailable") from None


of_the_session = [Depends(internal_caller("bff"))]


@router.post("/session", dependencies=of_the_session)
def session(body: ExternalSession):
    return decide(session_of, Person(body.issuer, body.subject, body.issued_at))


# What a person may do before having a company, when no API accepts them yet.


def person(body: ExternalPerson):
    return Person(body.issuer, body.subject, body.issued_at, body.email, body.email_verified, body.name)


@router.post("/sign-in", dependencies=of_the_session)
def sign_in(body: ExternalPerson, settings: Settings = Depends(get_settings)):
    """The first question of each session."""
    decide(session_of, person(body))
    decide(signed_in, person(body), settings.initial_admin_email)
    # Again: they may have just become the administrator.
    return decide(session_of, person(body))


@router.post("/companies", dependencies=of_the_session)
def create_company(body: NewCompany, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    made = decide(companies.create_company, person(body), body.company)
    if made["created"] and settings.tenant_lifecycle_demo:
        tenant_lifecycle.submit(db, settings, made["tenant_id"], "demo-v1", tenant_lifecycle.Command(operation="demo"))
    return made


# Rights of the person over their own data, also when they no longer belong to any company.


@router.post("/me/export", dependencies=of_the_session)
def export_me(body: ProvenPerson):
    return decide(account.export, person(body))


@router.post("/me/erase", dependencies=of_the_session)
def erase_me(body: ProvenPerson):
    return decide(account.erase, person(body), body.second_factor_at)


# Administration of the installation. Each action: what it does, what it needs and if it changes something.
PLATFORM = {
    "companies": (platform_admin.companies, CompanySearch, False),
    "plan": (platform_admin.change_plan, NewPlan, True),
    "status": (platform_admin.change_status, NewStatus, True),
    "purge": (platform_admin.purge, Purge, True),
    "messages": (platform_admin.messages, MessageSearch, False),
    "review-message": (platform_admin.review_message, MessageReview, False),
    "export-contact": (platform_admin.contact_data, ContactPerson, True),
    "erase-contact": (partial(platform_admin.contact_data, erase=True), ContactPerson, True),
    "audit": (platform_admin.audit, EventSearch, False),
}


@router.post("/platform/{action}", dependencies=of_the_session)
def platform(action: str, body: PlatformCall, settings: Settings = Depends(get_settings)):
    if action not in PLATFORM:
        raise HTTPException(404, "Unknown action")
    operation, model, critical = PLATFORM[action]
    # First who asks: nobody else learns what the action needs.
    by = decide(platform_admin.authorize, person(body), body.second_factor_at, critical)
    try:
        given = model.model_validate(body.input)
    except ValidationError:
        raise HTTPException(422, {"code": "INPUT_INVALID", "message": "Revisa los datos."}) from None
    return decide(lambda engine: operation(engine, settings, by, **given.model_dump()))


@router.post("/invitations/preview", dependencies=of_the_session)
def preview_invitation(body: Invited):
    return decide(team.preview, person(body), body.token)


@router.post("/invitations/accept", dependencies=of_the_session)
def accept_invitation(body: Invited):
    return decide(team.accept, person(body), body.token)


@router.post("/invitations/reject", dependencies=of_the_session)
def reject_invitation(body: Invited):
    return decide(team.reject, person(body), body.token)


@router.post("/context", dependencies=[Depends(internal_caller("agent"))])
def context(body: ExternalSubject, settings: Settings = Depends(get_settings)):
    found = decide(identity.external_context, body.issuer, body.subject, body.tenant_id, body.issued_at)
    # Without the credential of the session backend nobody has a second factor.
    given = identity.second_factor_at(body.sign_in, body.token_digest, settings.bff_caller_token)
    return {**found, "second_factor_at": given}


@router.post("/auth", dependencies=[Depends(internal_caller("agent"))])
def auth_authority(body: AuthAuthority):
    decide(identity.check_auth, body.actor_id, body.issued_at)
    return {"authority": "auth"}


def answer(settings, action, body):
    """The same two decisions for the requests of this API, without leaving the process."""
    try:
        if action == "context":
            return 200, context(ExternalSubject(**body), settings)
        return 200, auth_authority(AuthAuthority(**body))
    except HTTPException as error:
        return error.status_code, None
