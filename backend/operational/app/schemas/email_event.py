from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class EmailEventIn(BaseModel):
    """What Mail forwards of a signed provider event: identifiers only, never an address."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    event_type: Literal["delivered", "bounced", "complained"]
    message_id: str = Field(min_length=1, max_length=220)
    occurred_at: AwareDatetime


class EmailEventOut(BaseModel):
    # unknown: nobody here sent it, for example an account verification.
    status: Literal["recorded", "duplicate", "unknown"]

