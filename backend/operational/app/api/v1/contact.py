"""What the public site needs: its contact form and the privacy notice of each company. Nobody signs in here."""

import hashlib
import re
import secrets
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.api.internal import landing
from app.api.internal.identity import decide
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.network import client_address
from app.core.rate_limit import get_limiter
from app.schemas.company import valid_email
from app.services import companies

router = APIRouter(prefix="/api/v1/contact", tags=["Contact"])
public_router = APIRouter(prefix="/api/v1/public", tags=["Contact"])
COOKIE = "__Host-kronflow_contact"
MARKUP = re.compile(r"<[^>]*>")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def plain(value: str) -> str:
    if CONTROL.search(value) or MARKUP.search(value):
        raise ValueError("only plain text")
    return value


def text(limit: int, least: int = 0):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=least, max_length=limit), AfterValidator(plain)]


class ContactMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: text(120, 1)
    email: Annotated[str, Field(min_length=3, max_length=254), AfterValidator(valid_email)]
    company: text(120) = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+()\-\s]{0,32}$")] = ""
    message: text(2000, 1)
    accept_terms: bool = False
    # The name that the notice had in the first version of the form.
    accept_privacy_notice: bool = False
    privacy_notice_version: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,64}$")] = "2026-11-v1"
    # The same one when the browser tries again: the message is stored once.
    submission_id: UUID = Field(default_factory=uuid4)

    @model_validator(mode="after")
    def accepted(self):
        if not (self.accept_terms or self.accept_privacy_notice):
            raise ValueError("the privacy notice has to be accepted")
        return self


def proof(value: str) -> str:
    """The page can read this one and send it back. Another site can neither read it nor the cookie."""
    return hashlib.sha256(f"kronflow-contact {value}".encode()).hexdigest()


@router.get("/csrf")
def csrf(response: Response):
    value = secrets.token_urlsafe(32)
    response.set_cookie(COOKIE, value, max_age=3600, path="/", secure=True, httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return {"csrfToken": proof(value)}


@router.post("/messages", status_code=201)
def send_message(
    body: ContactMessage, request: Request, response: Response,
    x_csrf_token: str = Header(default="", alias="X-CSRFToken"), cookie: str = Cookie(default="", alias=COOKIE),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
):
    if not cookie or not secrets.compare_digest(proof(cookie).encode(), x_csrf_token.encode()):
        raise HTTPException(403, {"code": "CSRF_FAILED", "message": "Recarga la página e intenta de nuevo."})
    origin = client_address(request)
    if not get_limiter(settings).allow(f"contact:{origin}", settings.contact_rate_limit_per_minute):
        raise HTTPException(429, "Too many messages", {"Retry-After": "60"})
    response.headers["Cache-Control"] = "no-store"
    form = {
        **body.model_dump(exclude={"submission_id", "accept_privacy_notice"}), "accept_terms": True, "ip_address": origin,
        "user_agent": request.headers.get("user-agent", "")[:1000],
    }
    with db.begin():
        return landing.execute(db, "submit", {"key": str(body.submission_id), "form": form}, settings)


@public_router.get("/privacy-profile/{slug}")
def privacy_profile(slug: str):
    return decide(companies.privacy_profile, slug)
