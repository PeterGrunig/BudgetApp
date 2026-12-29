from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, ForeignKey, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    color: Mapped[str] = mapped_column(
        String(7), default="#64748b"
    )
    archived: Mapped[bool] = mapped_column(default=False, server_default=false(), nullable=False)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    undo_token: Mapped[str] = mapped_column(String(32), default=lambda: uuid4().hex,
                                            unique=True, nullable=False)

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


class CategoryPreference(Base):
    __tablename__ = "category_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    normalized_description: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    usage_count: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc),
                                                  onupdate=lambda: datetime.now(timezone.utc))
    category: Mapped[Category] = relationship()


class BudgetSettings(Base):
    __tablename__ = "budget_settings"
    __table_args__ = (CheckConstraint("id = 1"), CheckConstraint("period_days = 14"))

    id: Mapped[int] = mapped_column(primary_key=True)
    anchor_date: Mapped[date]
    tracking_start_date: Mapped[date]
    timezone_name: Mapped[str] = mapped_column(String(64), default="America/Denver")
    period_days: Mapped[int] = mapped_column(default=14)
    opening_unallocated_cents: Mapped[int] = mapped_column(default=0)
    auto_seed_defaults: Mapped[bool] = mapped_column(default=False)
    budget_status: Mapped[str] = mapped_column(String(16), default="inactive", nullable=False)
    activation_include_history: Mapped[bool] = mapped_column(default=False, nullable=False)


class CategoryBudget(Base):
    __tablename__ = "category_budgets"
    __table_args__ = (UniqueConstraint("category_id"), CheckConstraint("allocation_cents >= 0"))

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    allocation_cents: Mapped[int] = mapped_column(default=10000)
    active: Mapped[bool] = mapped_column(default=True)
    category: Mapped[Category] = relationship()


class BudgetPeriod(Base):
    __tablename__ = "budget_periods"
    __table_args__ = (UniqueConstraint("start_date"),
                      CheckConstraint("julianday(end_date) - julianday(start_date) = 14"))

    id: Mapped[int] = mapped_column(primary_key=True)
    start_date: Mapped[date]
    end_date: Mapped[date]


class BudgetAllocation(Base):
    __tablename__ = "budget_allocations"
    __table_args__ = (UniqueConstraint("period_id", "category_id"), CheckConstraint("allocation_cents >= 0"))

    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("budget_periods.id"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    allocation_cents: Mapped[int]
