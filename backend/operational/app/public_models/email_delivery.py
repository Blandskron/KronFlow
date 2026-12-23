from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EmailDelivery(Base):
    """Which job of which tenant sent an email, by the provider's identifier. It holds no address.

    A bounce arrives with that identifier and nothing else that says whose it is.
    """

    __tablename__ = "email_deliveries"

    message_id: Mapped[str] = mapped_column(String(220), primary_key=True)
    auth_tenant_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    outbox_job_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)
