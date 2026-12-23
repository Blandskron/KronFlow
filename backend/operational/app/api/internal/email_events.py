from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import internal_caller
from app.schemas.email_event import EmailEventIn, EmailEventOut
from app.services.email_event_service import record_email_event

router = APIRouter(prefix="/internal", tags=["Internal Email"], dependencies=[Depends(internal_caller("mail"))])


@router.post("/email-events", response_model=EmailEventOut)
def email_event(event: EmailEventIn, db: Session = Depends(get_db)):
    """A bounce or a complaint suppresses the contact in the tenant that sent the email. Repeating it changes nothing."""
    return EmailEventOut(status=record_email_event(db, event))
