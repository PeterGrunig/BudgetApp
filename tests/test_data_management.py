from datetime import date
from pathlib import Path
from contextlib import closing
import sqlite3
from tempfile import TemporaryDirectory
import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from time import sleep
from sqlalchemy.orm import sessionmaker

import pytest
from sqlalchemy import create_engine, select

from app.database import Base, initialize_database
from app.models import (BudgetAllocation, BudgetPeriod, BudgetSettings,
                        CategoryBudget, ProcessedTelegramMessage)
from app.services.categories import add_category, get_categories, get_category
from app.services.category_preferences import get_category_preferences, set_category_preference
from app.services.data_management import (backup_database, clear_category_preferences,
    clear_transactions, factory_reset, reset_budget_history_and_configuration)
from app.services.budgets import (ensure_periods_initialized, get_category_budgets,
    initialize_budget_configuration)
from app.services.transactions import (add_transaction, add_transactions_once, get_transactions,
    get_transaction, delete_transaction, delete_transaction_by_undo_token)


def _reset_in_separate_process(database_path, backup_path, events):
    from sqlalchemy import create_engine
    from app.services.data_management import factory_reset
    events.put("started")
    engine = create_engine(f"sqlite:///{Path(database_path).as_posix()}")
    factory_reset(bind=engine, backup_path=backup_path)
    engine.dispose()
    events.put("finished")


def test_consistent_sqlite_backup_includes_current_rows(db):
    category_id = add_category("Groceries")
    add_transaction(1250, "Lunch", category_id, date(2026, 1, 3))
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "snapshot.sqlite3"
        assert backup_database(backup_path, bind=db.kw["bind"]) == backup_path.resolve()
        connection = sqlite3.connect(backup_path)
        try:
            assert connection.execute("SELECT amount_cents FROM transactions").fetchone() == (1250,)
            assert connection.execute("SELECT name FROM categories").fetchone() == ("Groceries",)
        finally:
            connection.close()


def test_backup_restores_financial_state_and_passes_sqlite_checks(db, monkeypatch):
    from app.services import budgets, categories, category_preferences, transactions
    from app.services.budgets import (get_category_remaining, get_period_funding_summary,
                                      set_category_budget, update_budget_settings)

    engine = db.kw["bind"]
    hobbies = add_category("Hobbies")
    income = add_category("Income")
    set_category_budget(hobbies, 5000)
    update_budget_settings(opening_unallocated_cents=10_000)
    period = ensure_periods_initialized(date(2026, 1, 2))[0]
    add_transaction(25_000, "Paycheck", income, date(2026, 1, 3), "income")
    add_transaction(1_500, "Supplies", hobbies, date(2026, 1, 4))
    set_category_preference("craft supplies", hobbies)
    before_summary = get_period_funding_summary(period)
    before_remaining = get_category_remaining(hobbies, period)

    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "realistic-backup.sqlite3"
        restore_path = Path(temporary_directory) / "restored.sqlite3"
        backup_database(backup_path, bind=engine)

        delete_transaction(get_transactions()[0]["id"])
        clear_category_preferences(bind=engine,
                                   backup_path=Path(temporary_directory) / "preference-clear.sqlite3")
        with closing(sqlite3.connect(backup_path)) as source, closing(sqlite3.connect(restore_path)) as restored:
            source.backup(restored)
            restored.commit()
        restored_engine = create_engine(f"sqlite:///{restore_path.as_posix()}")
        try:
            with restored_engine.connect() as connection:
                assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
                assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []

            factory = sessionmaker(bind=restored_engine)
            with monkeypatch.context() as patch:
                patch.setattr(budgets, "SessionLocal", factory)
                patch.setattr(categories, "SessionLocal", factory)
                patch.setattr(category_preferences, "SessionLocal", factory)
                patch.setattr(transactions, "SessionLocal", factory)
                patch.setattr(budgets, "_local_today", lambda settings: date(2026, 1, 5))
                restored_summary = get_period_funding_summary(period)
                assert restored_summary == before_summary
                assert get_category_remaining(hobbies, period) == before_remaining
                assert len(get_transactions()) == 2
                assert get_category_preferences()[0]["normalized_description"] == "craft supplies"
        finally:
            restored_engine.dispose()


def test_telegram_message_save_is_atomic_when_any_category_is_invalid(db):
    category_id = add_category("Hobbies")
    from app.services.transactions import add_transactions_once

    rows = [
        {"category_id": category_id, "amount_cents": 500, "description": "Valid",
         "transaction_date": date(2026, 1, 3), "transaction_type": "expense"},
        {"category_id": 99999, "amount_cents": 700, "description": "Invalid",
         "transaction_date": date(2026, 1, 3), "transaction_type": "expense"},
    ]
    with pytest.raises(ValueError, match="Invalid category"):
        add_transactions_once(12, 88, rows, "original user message")
    assert get_transactions() == []
    with db() as session:
        assert session.scalar(select(ProcessedTelegramMessage.id)) is None
    rows.pop()
    assert add_transactions_once(12, 88, rows, "original user message")


def test_simultaneous_dashboard_and_telegram_writes_persist_once_each(db):
    category_id = add_category("Groceries")
    telegram_rows = [{"category_id": category_id, "amount_cents": 2500,
        "description": "Telegram lunch", "transaction_date": date(2026, 1, 3),
        "transaction_type": "expense"}]
    with ThreadPoolExecutor(max_workers=2) as workers:
        dashboard = workers.submit(add_transaction, 4000, "Dashboard purchase", category_id,
                                   date(2026, 1, 4))
        telegram = workers.submit(add_transactions_once, 12, 89, telegram_rows, "lunch")
        assert dashboard.result(timeout=5) > 0
        assert telegram.result(timeout=5)
    assert {row["description"] for row in get_transactions()} == {
        "Dashboard purchase", "Telegram lunch"}


def test_factory_reset_aborts_when_backup_cannot_be_created(db):
    category_id = add_category("Keep after failure")
    add_transaction(1234, "Recorded purchase", category_id, date(2026, 1, 3))
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        invalid_parent = Path(temporary_directory) / "not-a-directory"
        invalid_parent.write_text("occupied", encoding="ascii")
        with pytest.raises(OSError):
            factory_reset(bind=db.kw["bind"], backup_path=invalid_parent / "backup.sqlite3")
    assert get_category(category_id)["name"] == "Keep after failure"
    assert get_transactions()[0]["amount_cents"] == 1234


def test_budget_reset_preserves_transactions_categories_and_disables_default_reseed(db):
    engine = db.kw["bind"]
    category_id = add_category("Groceries")
    initialize_budget_configuration()
    ensure_periods_initialized(date(2026, 1, 3))
    add_transaction(2000, "Lunch", category_id, date(2026, 1, 3))
    set_category_preference("lunch", category_id)

    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "before-budget-reset.sqlite3"
        reset_budget_history_and_configuration(bind=engine, backup_path=backup_path)
        assert backup_path.exists()
        assert len(get_transactions()) == 1
        assert get_category(category_id)["name"] == "Groceries"
        assert get_category_preferences()
        with db() as session:
            assert session.scalar(select(BudgetPeriod.id)) is None
            assert session.scalar(select(BudgetAllocation.id)) is None
            assert session.scalar(select(CategoryBudget.id)) is None
            settings = session.get(BudgetSettings, 1)
            assert settings.opening_unallocated_cents == 0
            assert settings.auto_seed_defaults is False
        assert get_category_budgets() == []


def test_clear_transactions_preserves_categories_budgets_and_periods(db):
    engine = db.kw["bind"]
    category_id = add_category("Groceries")
    initialize_budget_configuration()
    periods = ensure_periods_initialized(date(2026, 1, 3))
    add_transactions_once(12, 44, [{"category_id": category_id, "amount_cents": 1500,
        "description": "Bread", "transaction_date": date(2026, 1, 3),
        "transaction_type": "expense"}], "bread")
    before = get_category_budgets()

    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "before-transaction-clear.sqlite3"
        clear_transactions(bind=engine, backup_path=backup_path)
        assert backup_path.exists()
        assert get_transactions() == []
        assert get_category_budgets() == before
        with db() as session:
            assert len(session.scalars(select(BudgetPeriod)).all()) == len(periods)
            assert session.scalar(select(ProcessedTelegramMessage.id)) is None


def test_clear_preferences_only_removes_learned_preferences(db):
    engine = db.kw["bind"]
    category_id = add_category("Hobbies")
    set_category_preference("lego", category_id)
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "before-preference-clear.sqlite3"
        clear_category_preferences(bind=engine, backup_path=backup_path)
        assert backup_path.exists()
        assert get_category_preferences() == []
        assert get_category(category_id)["name"] == "Hobbies"


def test_factory_reset_then_application_initialization_stays_clean(db):
    engine = db.kw["bind"]
    category_id = add_category("User category")
    income_id = add_category("Income")
    add_category("Uncategorized")
    initialize_budget_configuration()
    ensure_periods_initialized(date(2026, 1, 3))
    add_transaction(5000, "Pay", income_id, date(2026, 1, 3), "income")
    add_transaction(900, "Purchase", category_id, date(2026, 1, 3))
    set_category_preference("stm32 development board", category_id)

    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "before-factory-reset.sqlite3"
        factory_reset(bind=engine, backup_path=backup_path)
        assert backup_path.exists()
        assert get_transactions() == []
        assert get_category_preferences() == []
        assert {item["name"] for item in get_categories()} == {
            "Income", "Uncategorized"}
        with db() as session:
            assert session.scalar(select(BudgetPeriod.id)) is None
            assert session.scalar(select(BudgetAllocation.id)) is None
            assert session.scalar(select(CategoryBudget.id)) is None
            settings = session.get(BudgetSettings, 1)
            assert settings.opening_unallocated_cents == 0
            assert settings.auto_seed_defaults is False

        initialize_database(bind=engine)
        assert {item["name"] for item in get_categories()} == {
            "Income", "Uncategorized"}
        assert get_category_budgets() == []


def test_factory_reset_does_not_make_old_undo_token_target_new_transaction(db):
    engine = db.kw["bind"]
    category_id = add_category("Hobbies")
    old_id = add_transaction(500, "Old", category_id, date(2026, 1, 3))
    old_token = get_transaction(old_id)["undo_token"]
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        factory_reset(bind=engine, backup_path=Path(temporary_directory) / "reset.sqlite3")
    new_category = add_category("Hobbies")
    new_id = add_transaction(600, "New", new_category, date(2026, 1, 4))
    assert new_id == old_id
    assert delete_transaction_by_undo_token(old_token) is False
    assert get_transaction(new_id)["description"] == "New"


def test_factory_reset_waits_for_other_process_write_lock(db):
    engine = db.kw["bind"]
    database_path = engine.url.database
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup_path = Path(temporary_directory) / "cross-process-reset.sqlite3"
        context = multiprocessing.get_context("spawn")
        events = context.Queue()
        lock = sqlite3.connect(database_path, timeout=5)
        lock.execute("BEGIN IMMEDIATE")
        process = context.Process(target=_reset_in_separate_process,
                                  args=(database_path, str(backup_path), events))
        process.start()
        try:
            assert events.get(timeout=5) == "started"
            sleep(0.25)
            assert process.is_alive()
            lock.commit()
            process.join(timeout=10)
            assert process.exitcode == 0
            assert events.get(timeout=2) == "finished"
            assert backup_path.exists()
        finally:
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)
            lock.close()
