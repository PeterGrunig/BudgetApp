import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Category, Transaction  # noqa: F401
import app.services.categories as categories
import app.services.transactions as transactions
import app.services.category_preferences as category_preferences
import app.services.budgets as budgets


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("BUDGET_ANCHOR_DATE", "2026-01-02")
    monkeypatch.setenv("BUDGET_TRACKING_START_DATE", "2026-01-02")
    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(categories, "SessionLocal", factory)
    monkeypatch.setattr(transactions, "SessionLocal", factory)
    monkeypatch.setattr(category_preferences, "SessionLocal", factory)
    monkeypatch.setattr(budgets, "SessionLocal", factory)
    yield factory
    engine.dispose()
