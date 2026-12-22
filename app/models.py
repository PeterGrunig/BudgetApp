from datetime import date, datetime, timezone

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    color: Mapped[str] = mapped_column(
        String(7), default="#64748b"
    )


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)

    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id")
    )

    amount_cents: Mapped[int]
    description: Mapped[str] = mapped_column(String(255))
    date: Mapped[date]
    type: Mapped[str] = mapped_column(String(10))
    original_message: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc)
    )

    category: Mapped[Category] = relationship()


class ProcessedTelegramMessage(Base):
    __tablename__ = "processed_telegram_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int]
    message_id: Mapped[int]
    __table_args__ = (UniqueConstraint("chat_id", "message_id"),)
