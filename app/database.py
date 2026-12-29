from pathlib import Path
import sqlite3
from contextlib import closing
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "budget.db"

engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}")


@event.listens_for(engine, "connect")
def enable_foreign_keys(dbapi_connection, connection_record):
    dbapi_connection.execute("PRAGMA foreign_keys=ON")
    dbapi_connection.execute("PRAGMA busy_timeout=5000")


SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


def initialize_database(bind=engine) -> None:
    """Create new tables and add safe, non-destructive columns to existing tables."""
    from app import models  # noqa: F401

    inspector = inspect(bind)
    current_tables = set(inspector.get_table_names())
    has_categories = "categories" in inspector.get_table_names()
    category_columns = {column["name"] for column in inspector.get_columns("categories")} if has_categories else set()
    needs_category_migration = has_categories and not {"description", "archived"}.issubset(category_columns)
    transaction_columns = ({column["name"] for column in inspector.get_columns("transactions")}
                           if "transactions" in current_tables else set())
    needs_undo_migration = "transactions" in current_tables and "undo_token" not in transaction_columns
    budget_tables = {"budget_settings", "category_budgets", "budget_periods", "budget_allocations"}
    needs_budget_migration = has_categories and not budget_tables.issubset(current_tables)
    settings_columns = ({column["name"] for column in inspector.get_columns("budget_settings")}
                        if "budget_settings" in current_tables else set())
    needs_funding_migration = "budget_settings" in current_tables and not {
        "opening_unallocated_cents", "auto_seed_defaults", "budget_status", "activation_include_history"
    }.issubset(settings_columns)
    if (needs_category_migration or needs_undo_migration or needs_budget_migration or needs_funding_migration) and bind is engine and DB_PATH.exists():
        backup_path = DB_PATH.with_suffix(".before_biweekly_budget_migration.sqlite3")
        # sqlite3.Connection's context manager commits or rolls back, but does
        # not close the connection. Close both explicitly for Windows safety.
        with closing(sqlite3.connect(DB_PATH)) as source, closing(sqlite3.connect(backup_path)) as backup:
            source.backup(backup)
    Base.metadata.create_all(bind)
    columns = {column["name"] for column in inspect(bind).get_columns("categories")}
    if "description" not in columns or "archived" not in columns:
        with bind.begin() as connection:
            if "description" not in columns:
                connection.execute(text("ALTER TABLE categories ADD COLUMN description TEXT NOT NULL DEFAULT ''"))
            if "archived" not in columns:
                connection.execute(text("ALTER TABLE categories ADD COLUMN archived BOOLEAN NOT NULL DEFAULT 0"))
    if "transactions" in inspect(bind).get_table_names():
        tx_columns = {column["name"] for column in inspect(bind).get_columns("transactions")}
        if "undo_token" not in tx_columns:
            with bind.begin() as connection:
                connection.execute(text("ALTER TABLE transactions ADD COLUMN undo_token VARCHAR(32)"))
                connection.execute(text("UPDATE transactions SET undo_token = lower(hex(randomblob(16))) WHERE undo_token IS NULL"))
                connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_transactions_undo_token ON transactions (undo_token)"))
    if "budget_settings" in inspect(bind).get_table_names():
        settings_columns = {column["name"] for column in inspect(bind).get_columns("budget_settings")}
        with bind.begin() as connection:
            if "opening_unallocated_cents" not in settings_columns:
                connection.execute(text("ALTER TABLE budget_settings ADD COLUMN opening_unallocated_cents INTEGER NOT NULL DEFAULT 0"))
            if "auto_seed_defaults" not in settings_columns:
                connection.execute(text("ALTER TABLE budget_settings ADD COLUMN auto_seed_defaults BOOLEAN NOT NULL DEFAULT 0"))
            else:
                # Earlier releases used this flag for implicit test budgets. Keep
                # saved allocations but stop creating more during normal startup.
                connection.execute(text("UPDATE budget_settings SET auto_seed_defaults = 0"))
            if "budget_status" not in settings_columns:
                connection.execute(text("ALTER TABLE budget_settings ADD COLUMN budget_status VARCHAR(16) NOT NULL DEFAULT 'inactive'"))
                if "budget_periods" in inspect(bind).get_table_names():
                    connection.execute(text("UPDATE budget_settings SET budget_status = 'active' WHERE EXISTS (SELECT 1 FROM budget_periods)"))
            if "activation_include_history" not in settings_columns:
                connection.execute(text("ALTER TABLE budget_settings ADD COLUMN activation_include_history BOOLEAN NOT NULL DEFAULT 0"))
    from app.services.categories import CATEGORY_DESCRIPTIONS
    with bind.begin() as connection:
        for name, description in CATEGORY_DESCRIPTIONS.items():
            connection.execute(text(
                "UPDATE categories SET description = :description WHERE name = :name AND (description IS NULL OR trim(description) = '')"
            ), {"name": name, "description": description})
    with bind.connect() as connection:
        connection.execute(text("PRAGMA journal_mode=WAL"))
    from app.services.budgets import initialize_budget_configuration
    initialize_budget_configuration(bind=bind)
