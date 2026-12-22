"""KronFlow personal data. No identity-provider credentials or CRM schema access."""

from datetime import datetime
from sqlalchemy import BigInteger, DateTime, String, LargeBinary, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ProductProfile(Base):
    __tablename__ = "product_profiles"
    user_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )
    display_name: Mapped[str] = mapped_column(String(160))
    phone: Mapped[str] = mapped_column(String(32))
    timezone: Mapped[str] = mapped_column(String(64))
    locale: Mapped[str] = mapped_column(String(16))
    avatar: Mapped[bytes | None] = mapped_column(LargeBinary)
    avatar_digest: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(BigInteger)


class ProductAudit(Base):
    __tablename__ = "product_audit"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, index=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    event: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    details: Mapped[dict] = mapped_column(JSON)


class ProductErasure(Base):
    __tablename__ = "product_erasures"
    user_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )
    erased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
