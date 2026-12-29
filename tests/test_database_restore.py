from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.services import data_management, database_restore
from app.services.budgets import (ensure_periods_initialized, get_category_remaining,
    get_category_rollover, get_period_funding_summary, set_category_budget, update_budget_settings)
from app.services.categories import add_category, get_categories, get_category
from app.services.category_preferences import get_category_preferences, set_category_preference
from app.services.transactions import (add_transaction, add_transactions_once,
    delete_transaction_by_undo_token, get_transaction, get_transactions)
from app.web.server import create_app


def _csrf(html: str) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def _financial_fixture():
    hobbies = add_category("Hobbies")
    groceries = add_category("Groceries")
    income = add_category("Income")
    set_category_budget(hobbies, 10_000)
    set_category_budget(groceries, 10_000)
    update_budget_settings(opening_unallocated_cents=20_000)
    first, second = ensure_periods_initialized(date(2026, 1, 16))
    add_transaction(50_000, "Paycheck", income, date(2026, 1, 3), "income")
    add_transaction(15_000, "Large hobby purchase", hobbies, date(2026, 1, 4))
    add_transaction(2_000, "Groceries", groceries, date(2026, 1, 5))
    add_transaction(500, "More groceries", groceries, date(2026, 1, 17))
    set_category_preference("craft supplies", hobbies)
    ids = add_transactions_once(44, 81, [{"category_id": hobbies, "amount_cents": 700,
        "description": "LEGO parts", "transaction_date": date(2026, 1, 18),
        "transaction_type": "expense"}], "$7 LEGO parts")
    return hobbies, groceries, income, first, second, ids[0]


def test_backup_listing_creation_download_and_path_safety(db, monkeypatch):
    engine = db.kw["bind"]
    monkeypatch.setattr(data_management, "engine", engine)
    category_id = add_category("Groceries")
    add_transaction(1234, "Lunch", category_id, date(2026, 1, 3))
    backup_file = Path(engine.url.database).parent / "test.backup-20260103-120000-000000.sqlite3"
    data_management.backup_database(backup_file, bind=engine)
    rows = database_restore.list_database_backups(database_path=engine.url.database)
    item = next(row for row in rows if row["name"] == backup_file.name)
    assert item["size_bytes"] == backup_file.stat().st_size
    assert item["reason"] == "Manual or scheduled backup"
    assert item["created_at"] is not None
    assert database_restore.resolve_backup_name(
        backup_file.name, database_path=engine.url.database) == backup_file.resolve()
    for invalid in ("../budget.db", "..\\budget.db", "other.sqlite3", "test.backup.sqlite3"):
        with pytest.raises(database_restore.BackupValidationError):
            database_restore.resolve_backup_name(invalid, database_path=engine.url.database)

    client = TestClient(create_app(initialize=False), client=("127.0.0.1", 52000))
    page = client.get("/settings")
    assert backup_file.name in page.text and "Database backups" in page.text
    download = client.get(f"/settings/data/backups/{backup_file.name}/download")
    assert download.status_code == 200
    assert download.content[:16] == b"SQLite format 3\x00"
    token = _csrf(page.text)
    assert client.post("/settings/data/backups/create").status_code == 403
    created = client.post("/settings/data/backups/create", data={"csrf_token": token},
                          follow_redirects=False)
    assert created.status_code == 303 and "backup-created" in created.headers["location"]


def test_backup_validation_rejects_corrupt_unrelated_and_incompatible_files(db):
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        root = Path(temporary_directory)
        corrupt = root / "corrupt.sqlite3"
        corrupt.write_bytes(b"not sqlite")
        with pytest.raises(database_restore.BackupValidationError):
            database_restore.inspect_database_backup(corrupt)

        unrelated = root / "unrelated.sqlite3"
        with closing(sqlite3.connect(unrelated)) as connection:
            connection.execute("CREATE TABLE unrelated (id INTEGER)")
        with pytest.raises(database_restore.BackupValidationError, match="not a BudgetApp"):
            database_restore.inspect_database_backup(unrelated)

        incompatible = root / "incompatible.sqlite3"
        with closing(sqlite3.connect(incompatible)) as connection:
            connection.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT, color TEXT)")
            connection.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY, category_id INTEGER, amount_cents INTEGER, description TEXT, date DATE, type TEXT, created_at DATETIME)")
        with pytest.raises(database_restore.BackupValidationError, match="schema"):
            database_restore.inspect_database_backup(incompatible)


def test_existing_migrations_upgrade_only_a_supported_older_backup(db):
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        old_path = Path(temporary_directory) / "older.sqlite3"
        with closing(sqlite3.connect(old_path)) as connection:
            connection.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name VARCHAR(50) UNIQUE, color VARCHAR(7))")
            connection.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL REFERENCES categories(id), amount_cents INTEGER NOT NULL, description VARCHAR(255) NOT NULL, date DATE NOT NULL, type VARCHAR(10) NOT NULL, original_message TEXT, created_at DATETIME NOT NULL)")
            connection.execute("INSERT INTO categories (id, name, color) VALUES (7, 'Hobbies', '#64748b')")
            connection.execute("INSERT INTO transactions (id, category_id, amount_cents, description, date, type, original_message, created_at) VALUES (9, 7, 500, 'Parts', '2026-01-03', 'expense', 'parts', '2026-01-03 00:00:00')")
            connection.commit()
        summary = database_restore.inspect_database_backup(old_path)
        assert summary["transaction_count"] == 1
        assert summary["category_count"] == 1
        with closing(sqlite3.connect(old_path)) as connection:
            category_columns = {row[1] for row in connection.execute("PRAGMA table_info(categories)")}
            transaction_columns = {row[1] for row in connection.execute("PRAGMA table_info(transactions)")}
        assert "description" not in category_columns
        assert "undo_token" not in transaction_columns


def test_restore_replaces_state_and_preserves_financial_calculations(db):
    engine = db.kw["bind"]
    hobbies, groceries, income, first, second, telegram_transaction = _financial_fixture()
    expected_first = get_period_funding_summary(first)
    expected_second = get_period_funding_summary(second)
    expected_hobbies = get_category_remaining(hobbies, second)
    expected_groceries = get_category_remaining(groceries, second)
    assert get_category_rollover(hobbies, second) == -5_000
    assert get_category_rollover(groceries, second) == 8_000
    old_undo = get_transaction(telegram_transaction)["undo_token"]

    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup = Path(temporary_directory) / "selected.sqlite3"
        safety = Path(temporary_directory) / "before-restore.sqlite3"
        data_management.backup_database(backup, bind=engine)
        after_backup_category = add_category("After backup")
        later_id = add_transaction(999, "After snapshot", after_backup_category, date(2026, 1, 19))
        later_undo = get_transaction(later_id)["undo_token"]

        preview = database_restore.inspect_database_backup(backup)
        assert preview["transaction_count"] == 5
        assert preview["category_count"] == 3
        assert preview["budget_status"] == "active"
        assert preview["most_recent_transaction_date"] == "2026-01-18"
        result = database_restore.restore_database(
            backup, database_path=engine.url.database, bind=engine,
            pre_restore_backup_path=safety)
        assert result["pre_restore_backup"] == safety.resolve()
        assert safety.is_file()

        assert get_category(after_backup_category) is None
        assert {row["name"] for row in get_categories()} == {
            "Hobbies", "Groceries", "Income"}
        assert len(get_transactions()) == 5
        assert get_category_preferences()[0]["normalized_description"] == "craft supplies"
        assert get_category_remaining(hobbies, second) == expected_hobbies
        assert get_category_remaining(groceries, second) == expected_groceries
        assert get_period_funding_summary(first) == expected_first
        assert get_period_funding_summary(second) == expected_second
        assert add_transactions_once(44, 81, [{"category_id": hobbies, "amount_cents": 700,
            "description": "LEGO parts", "transaction_date": date(2026, 1, 18),
            "transaction_type": "expense"}], "$7 LEGO parts") is None
        assert get_transaction(telegram_transaction)["undo_token"] == old_undo

        # A fresh SQLAlchemy engine models application restart after offline restore.
        reopened = create_engine(f"sqlite:///{Path(engine.url.database).as_posix()}")
        try:
            from app.database import initialize_database
            initialize_database(bind=reopened)
            with reopened.connect() as connection:
                assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
                assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
                assert connection.exec_driver_sql("SELECT COUNT(*) FROM transactions").scalar_one() == 5
        finally:
            reopened.dispose()

        reused_id = add_transaction(150, "Unrelated after restore", hobbies, date(2026, 1, 19))
        assert reused_id == later_id
        assert get_transaction(reused_id)["undo_token"] != later_undo
        assert delete_transaction_by_undo_token(later_undo) is False
        assert get_transaction(reused_id)["description"] == "Unrelated after restore"


def test_restore_aborts_when_pre_restore_backup_fails(db, monkeypatch):
    engine = db.kw["bind"]
    category_id = add_category("Original")
    add_transaction(500, "Keep this transaction", category_id, date(2026, 1, 3))
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup = Path(temporary_directory) / "source.sqlite3"
        data_management.backup_database(backup, bind=engine)
        add_category("Current state")
        before = {item["name"] for item in get_categories()}
        monkeypatch.setattr(data_management, "backup_database",
                            lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            database_restore.restore_database(backup, database_path=engine.url.database,
                                              bind=engine,
                                              pre_restore_backup_path=Path(temporary_directory) / "required.sqlite3")
        assert {item["name"] for item in get_categories()} == before
        assert get_transactions()[0]["description"] == "Keep this transaction"


def test_restore_failure_recovers_from_pre_restore_snapshot(db, monkeypatch):
    engine = db.kw["bind"]
    category_id = add_category("Original")
    add_transaction(500, "Must survive failed restore", category_id, date(2026, 1, 3))
    original = database_restore._replace_database
    calls = 0

    def fail_once(source, destination):
        nonlocal calls
        calls += 1
        if calls == 1:
            with closing(sqlite3.connect(destination)) as connection:
                connection.execute("DROP TABLE transactions")
                connection.commit()
            raise OSError("simulated restore write failure")
        return original(source, destination)

    monkeypatch.setattr(database_restore, "_replace_database", fail_once)
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        backup = Path(temporary_directory) / "valid-source.sqlite3"
        data_management.backup_database(backup, bind=engine)
        with pytest.raises(RuntimeError, match="database was recovered"):
            database_restore.restore_database(backup, database_path=engine.url.database,
                bind=engine, pre_restore_backup_path=Path(temporary_directory) / "safety.sqlite3")
    assert get_transactions()[0]["description"] == "Must survive failed restore"
    assert get_category(category_id)["name"] == "Original"
