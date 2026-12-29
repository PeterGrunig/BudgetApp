"""Backups and explicit destructive data-management operations."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3

from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.database import DB_PATH, SessionLocal, engine
from app.models import (BudgetAllocation, BudgetPeriod, BudgetSettings,
                        Category, CategoryBudget, CategoryPreference,
                        ProcessedTelegramMessage, Transaction)


def _database_file(bind) -> Path:
    database = bind.url.database
    return Path(database).expanduser().resolve() if database and database != ":memory:" else DB_PATH


def backup_database(destination: str | Path | None = None, *, bind=engine) -> Path:
    """Create a consistent SQLite snapshot, including committed WAL contents."""
    if destination is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        database_file = _database_file(bind)
        destination = database_file.with_name(f"{database_file.stem}.backup-{stamp}.sqlite3")
    path = Path(destination).expanduser().resolve()
    source_name = bind.url.database
    if source_name and source_name != ":memory:" and path == Path(source_name).expanduser().resolve():
        raise ValueError("Backup destination must be different from the live database")
    path.parent.mkdir(parents=True, exist_ok=True)
    with bind.connect() as source:
        source_db = source.connection.driver_connection
        with closing(sqlite3.connect(path)) as backup:
            source_db.backup(backup)
            backup.commit()
    return path


def _session_factory(bind):
    return SessionLocal if bind is engine else sessionmaker(bind=bind)


def _backup_before(operation: str, bind, backup_path: str | Path | None) -> Path:
    if backup_path is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        database_file = _database_file(bind)
        backup_path = database_file.with_name(f"{database_file.stem}.{operation}-{stamp}.sqlite3")
    return backup_database(backup_path, bind=bind)


def reset_budget_history_and_configuration(*, bind=engine,
                                           backup_path: str | Path | None = None) -> Path:
    """Clear period snapshots and budget defaults, preserving transactions/categories.

    Settings return to environment/default dates with a zero opening balance.
    Automatic $100 test defaults are disabled until explicitly configured.
    """
    backup = _backup_before("before-budget-reset", bind, backup_path)
    factory = _session_factory(bind)
    from app.services.budgets import _initial_values

    with factory.begin() as session:
        session.execute(delete(BudgetAllocation))
        session.execute(delete(BudgetPeriod))
        session.execute(delete(CategoryBudget))
        session.execute(delete(BudgetSettings))
        session.add(BudgetSettings(**_initial_values(auto_seed_defaults=False)))
    return backup


def clear_transactions(*, bind=engine, backup_path: str | Path | None = None) -> Path:
    """Delete transactions and Telegram deduplication keys; preserve all budgets/categories."""
    backup = _backup_before("before-transaction-clear", bind, backup_path)
    factory = _session_factory(bind)
    with factory.begin() as session:
        session.execute(delete(ProcessedTelegramMessage))
        session.execute(delete(Transaction))
    return backup


def clear_category_preferences(*, bind=engine,
                               backup_path: str | Path | None = None) -> Path:
    """Delete learned category preferences only."""
    backup = _backup_before("before-preference-clear", bind, backup_path)
    factory = _session_factory(bind)
    with factory.begin() as session:
        session.execute(delete(CategoryPreference))
    return backup


def factory_reset(*, bind=engine, backup_path: str | Path | None = None) -> Path:
    """Clear user data and leave only Income and Uncategorized system categories.

    Environment/API configuration files and application source are untouched.
    Budget dates reset from environment/defaults, opening funds return to zero,
    and automatic testing allocations remain disabled after application startup.
    """
    backup = _backup_before("before-factory-reset", bind, backup_path)
    factory = _session_factory(bind)
    from app.services.budgets import _initial_values
    from app.services.categories import CATEGORY_DESCRIPTIONS

    with factory.begin() as session:
        session.execute(delete(ProcessedTelegramMessage))
        session.execute(delete(Transaction))
        session.execute(delete(CategoryPreference))
        session.execute(delete(BudgetAllocation))
        session.execute(delete(BudgetPeriod))
        session.execute(delete(CategoryBudget))
        session.execute(delete(BudgetSettings))

        system_names = {"income", "uncategorized"}
        categories = session.scalars(select(Category)).all()
        kept = {}
        for category in categories:
            key = category.name.casefold()
            if key not in system_names:
                session.delete(category)
                continue
            canonical = "Income" if key == "income" else "Uncategorized"
            if canonical in kept:
                session.delete(category)
                continue
            category.name = canonical
            category.description = CATEGORY_DESCRIPTIONS[canonical]
            category.color = "#64748b"
            kept[canonical] = category
        session.flush()
        for name in ("Income", "Uncategorized"):
            if name not in kept:
                session.add(Category(name=name, description=CATEGORY_DESCRIPTIONS[name],
                                     color="#64748b"))
        session.add(BudgetSettings(**_initial_values(auto_seed_defaults=False)))
    return backup
