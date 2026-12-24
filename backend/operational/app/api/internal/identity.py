"""Who a person of KronIAM is in KronFlow, for the session backend and for the other API."""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.core.database import engine
from app.core.security import internal_caller
from app.schemas.company import ExternalPerson, Invited, NewCompany, NewPlan
from app.schemas.identity import AuthAuthority, ExternalSession, ExternalSubject
from app.services import companies, team
from app.services import identity_authority as identity
from app.services.admin_migrations import migrate
from app.services.company_store import Person, Refused, signed_in
from app.services.identity_authority import Denied, external_session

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
    return decide(external_session, body.issuer, body.subject, body.issued_at)


# What a person may do before having a company, when no API accepts them yet.


def person(body: ExternalPerson):
    return Person(body.issuer, body.subject, body.issued_at, body.email, body.email_verified, body.name)


@router.post("/sign-in", dependencies=of_the_session)
def sign_in(body: ExternalPerson, settings: Settings = Depends(get_settings)):
    """The first question of each session."""
    found = decide(external_session, body.issuer, body.subject, body.issued_at)
    decide(signed_in, person(body), settings.initial_admin_email)
    return found


@router.post("/companies", dependencies=of_the_session)
def create_company(body: NewCompany):
    return decide(companies.create_company, person(body), body.company)


@router.post("/companies/{tenant_id}/plan", dependencies=of_the_session)
def change_plan(tenant_id: int, body: NewPlan):
    return decide(companies.change_plan, person(body), body.second_factor_at, tenant_id, body.plan)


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
