"""First-party landing enquiries, independent of CRM tenant schemas."""

from datetime import datetime
from sqlalchemy import String, DateTime, BigInteger, Boolean, Text, func
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class LandingMessage(Base):
    __tablename__ = "landing_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), index=True)
    company: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
    accept_terms: Mapped[bool] = mapped_column(Boolean)
    privacy_notice_version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    submission: Mapped[str | None] = mapped_column(String(64), unique=True)
    delivery: Mapped[str] = mapped_column(String(16))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
