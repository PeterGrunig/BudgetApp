import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from tempfile import TemporaryDirectory
from pathlib import Path

from app.database import Base
from app.models import Category, Transaction, BudgetSettings  # noqa: F401
from datetime import date
import app.services.categories as categories
import app.services.transactions as transactions
import app.services.category_preferences as category_preferences
import app.services.budgets as budgets


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("BUDGET_ANCHOR_DATE", "2026-01-02")
    monkeypatch.setenv("BUDGET_TRACKING_START_DATE", "2026-01-02")
    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        db_path = Path(temporary_directory) / "test.sqlite3"
        engine = create_engine(f"sqlite:///{db_path.as_posix()}", connect_args={"check_same_thread": False})
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        monkeypatch.setattr(categories, "SessionLocal", factory)
        monkeypatch.setattr(transactions, "SessionLocal", factory)
        monkeypatch.setattr(category_preferences, "SessionLocal", factory)
        monkeypatch.setattr(budgets, "SessionLocal", factory)
        with factory.begin() as session:
            session.add(BudgetSettings(id=1, anchor_date=date(2026, 1, 2),
                tracking_start_date=date(2026, 1, 2), timezone_name="UTC", period_days=14,
                opening_unallocated_cents=0, auto_seed_defaults=True,
                budget_status="active", activation_include_history=False))
        yield factory
        engine.dispose()


@pytest.fixture
def file_engine():
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        path = Path(temporary_directory) / "migration.sqlite3"
        engine = create_engine(f"sqlite:///{path.as_posix()}")
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        yield engine
        engine.dispose()
