from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.identity import ExternalSession
from app.services.contact_points import normalize_email


def valid_email(value: str) -> str:
    found = normalize_email(value)
    if value and not found:
        raise ValueError("must be an email address")
    return found or ""


def valid_link(value: str) -> str:
    if value and not value.startswith(("https://", "http://")):
        raise ValueError("must be a web address")
    return value


def line(limit: int, least: int = 0):
    """One line of text: no control characters, which could forge a line of a mail."""
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=least, max_length=limit, pattern=r"^[^\x00-\x1f\x7f]*$")]


Email = Annotated[str, Field(max_length=254), AfterValidator(valid_email)]
Link = Annotated[line(200), AfterValidator(valid_link)]
Country = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")]
Plan = Literal["free", "starter", "pro", "enterprise"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CompanyCreate(Strict):
    name: line(180, 1)
    legal_name: line(220) = ""
    tax_id: line(64) = ""
    country: Country = "CL"


class CompanyUpdate(Strict):
    name: line(180, 1) | None = None
    legal_name: line(220) | None = None
    tax_id: line(64) | None = None
    country: Country | None = None
    privacy_jurisdiction: Literal["CL", "EU", "LATAM"] | None = None
    dpo_contact_email: Email | None = None
    privacy_policy_url: Link | None = None


class MemberUpdate(Strict):
    role_codes: list[line(64, 1)] | None = Field(default=None, min_length=1, max_length=10)
    status: Literal["active", "suspended"] | None = None

    @model_validator(mode="after")
    def something(self):
        if self.role_codes is None and self.status is None:
            raise ValueError("nothing to change")
        return self


class InvitationCreate(Strict):
    email: Annotated[str, Field(min_length=3, max_length=254), AfterValidator(valid_email)]
    role_code: line(64, 1) = "VIEWER"
    expires_in_days: int = Field(default=7, ge=1, le=30)


class ExternalPerson(ExternalSession):
    """What the session backend read in the ID token of the person."""

    email: str = Field(default="", max_length=254)
    email_verified: bool = False
    name: str = Field(default="", max_length=150)


class NewCompany(ExternalPerson):
    company: CompanyCreate


class NewPlan(ExternalPerson):
    plan: Plan
    # When they last gave a second factor. The session backend answers for it, as for the rest.
    second_factor_at: int | None = None


class Invited(ExternalPerson):
    token: str = Field(min_length=20, max_length=128)
