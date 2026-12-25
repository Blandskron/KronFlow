"""Pictures that KronFlow shows: the avatar of a person and the logo of a company. Never the original file."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProductMedia(Base):
    __tablename__ = "product_media"
    __table_args__ = (UniqueConstraint("kind", "owner_id"),)

    # Random, and part of the address: whoever has it sees the picture, as with any image of a web page.
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    # An actor or a company, depending on the kind.
    owner_id: Mapped[int] = mapped_column(BigInteger)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
