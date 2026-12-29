"""Backups and explicit destructive data-management operations."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3

from sqlalchemy import delete, select

from app.database import DB_PATH, engine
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


def get_latest_backup(*, bind=engine) -> tuple[Path, datetime] | None:
    """Find the most recently modified backup created by this service."""
    database_file = _database_file(bind)
    candidates = [path for path in database_file.parent.glob(f"{database_file.stem}.*.sqlite3")
                  if path.is_file() and path != database_file]
    if not candidates:
        return None
    latest = max(candidates, key=lambda path: path.stat().st_mtime)
    return latest, datetime.fromtimestamp(latest.stat().st_mtime).astimezone()


def _locked_backup_and_write(bind, backup_path, statements, inserts=()):
    """Hold SQLite's cross-process reserved write lock across backup and reset."""
    path = Path(backup_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    source_file = bind.url.database
    if source_file and source_file != ":memory:" and path == Path(source_file).expanduser().resolve():
        raise ValueError("Backup destination must be different from the live database")
    if not source_file or source_file == ":memory:":
        # In-memory SQLite has no other process or connection to coordinate.
        backup_database(path, bind=bind)
        with bind.begin() as source:
            for statement, values in statements:
                source.execute(statement, values or {})
            for statement, values in inserts:
                source.execute(statement, values)
        return path
    with bind.connect() as source:
        source.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            with closing(sqlite3.connect(source_file)) as snapshot_source, closing(sqlite3.connect(path)) as backup:
                snapshot_source.backup(backup)
                backup.commit()
            for statement, values in statements:
                source.execute(statement, values or {})
            for statement, values in inserts:
                source.execute(statement, values)
            source.commit()
        except Exception:
            source.rollback()
            raise
    return path


def _backup_path(operation, bind, backup_path):
    if backup_path is not None:
        return backup_path
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    db = _database_file(bind)
    return db.with_name(f"{db.stem}.{operation}-{stamp}.sqlite3")


def reset_budget_history_and_configuration(*, bind=engine,
                                           backup_path: str | Path | None = None) -> Path:
    """Clear period snapshots and budget defaults, preserving transactions/categories.

    Settings return to environment/default dates with a zero opening balance.
    Automatic $100 test defaults are disabled until explicitly configured.
    """
    backup_path = _backup_path("before-budget-reset", bind, backup_path)
    from app.services.budgets import _initial_values
    values = _initial_values(auto_seed_defaults=False)
    return _locked_backup_and_write(bind, backup_path, [
        (delete(BudgetAllocation), None), (delete(BudgetPeriod), None),
        (delete(CategoryBudget), None), (delete(BudgetSettings), None),
    ], [(BudgetSettings.__table__.insert(), values)])


def clear_transactions(*, bind=engine, backup_path: str | Path | None = None) -> Path:
    """Delete transactions and Telegram deduplication keys; preserve all budgets/categories."""
    backup_path = _backup_path("before-transaction-clear", bind, backup_path)
    return _locked_backup_and_write(bind, backup_path, [
        (delete(ProcessedTelegramMessage), None), (delete(Transaction), None)])


def clear_category_preferences(*, bind=engine,
                               backup_path: str | Path | None = None) -> Path:
    """Delete learned category preferences only."""
    backup_path = _backup_path("before-preference-clear", bind, backup_path)
    return _locked_backup_and_write(bind, backup_path, [(delete(CategoryPreference), None)])


def factory_reset(*, bind=engine, backup_path: str | Path | None = None) -> Path:
    """Clear user data and leave only Income and Uncategorized system categories.

    Environment/API configuration files and application source are untouched.
    Budget dates reset from environment/defaults, opening funds return to zero,
    and automatic testing allocations remain disabled after application startup.
    """
    backup_path = _backup_path("before-factory-reset", bind, backup_path)
    from app.services.budgets import _initial_values
    from app.services.categories import CATEGORY_DESCRIPTIONS

    statements = [(delete(ProcessedTelegramMessage), None), (delete(Transaction), None),
        (delete(CategoryPreference), None), (delete(BudgetAllocation), None),
        (delete(BudgetPeriod), None), (delete(CategoryBudget), None), (delete(BudgetSettings), None),
        (delete(Category), None)]
    inserts = [(Category.__table__.insert(), {"name": name,
        "description": CATEGORY_DESCRIPTIONS[name], "color": "#64748b", "archived": False})
        for name in ("Income", "Uncategorized")]
    inserts.append((BudgetSettings.__table__.insert(), _initial_values(auto_seed_defaults=False)))
    return _locked_backup_and_write(bind, backup_path, statements, inserts)
