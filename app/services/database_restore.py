"""Safe offline backup inspection and SQLite restoration helpers.

Restoration is intentionally offline. Stop both Telegram and dashboard processes
before calling ``restore_database`` so no other process can keep stale SQLite
connections open while the active database is replaced.
"""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import re
import sqlite3
import tempfile

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine

from app import models as _models  # noqa: F401 - register expected application schema
from app.database import Base, DB_PATH, engine as application_engine, initialize_database

MAX_BACKUP_SIZE_BYTES = 1024 * 1024 * 1024
_BACKUP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.sqlite3$")
_CORE_COLUMNS = {
    "categories": {"id", "name", "color"},
    "transactions": {"id", "category_id", "amount_cents", "description", "date", "type",
                     "original_message", "created_at"},
}


class BackupValidationError(ValueError):
    """The selected file is not a restorable BudgetApp SQLite database."""


def list_database_backups(*, database_path: str | Path = DB_PATH) -> list[dict]:
    """List known backup files in the database directory without exposing paths."""
    database = Path(database_path).expanduser().resolve()
    prefix = database.stem + "."
    rows = []
    try:
        candidates = database.parent.iterdir()
        for path in candidates:
            if (not path.name.startswith(prefix) or not path.name.endswith(".sqlite3")
                    or not path.is_file() or path.resolve().parent != database.parent):
                continue
            stat = path.stat()
            rows.append({"name": path.name,
                         "created_at": datetime.fromtimestamp(stat.st_mtime).astimezone(),
                         "size_bytes": stat.st_size,
                         "reason": _backup_reason(path.name, database.stem)})
    except OSError:
        return []
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


def resolve_backup_name(name: str, *, database_path: str | Path = DB_PATH) -> Path:
    """Resolve a listed backup name under the private database directory only."""
    if (not name or name in {".", ".."} or Path(name).name != name
            or "/" in name or "\\" in name or not _BACKUP_NAME.fullmatch(name)):
        raise BackupValidationError("Invalid backup selection")
    database = Path(database_path).expanduser().resolve()
    candidate = (database.parent / name).resolve()
    if candidate.parent != database.parent or not candidate.is_file():
        raise BackupValidationError("Backup was not found")
    if not name.startswith(database.stem + "."):
        raise BackupValidationError("Backup was not found")
    return candidate


def inspect_database_backup(source: str | Path) -> dict:
    """Validate and summarize a backup, migrating only a temporary copy."""
    source_path = Path(source).expanduser().resolve()
    _check_source_file(source_path)
    with tempfile.TemporaryDirectory(prefix="budget-backup-check-") as temporary_directory:
        staged = Path(temporary_directory) / "validated.sqlite3"
        _copy_database(source_path, staged)
        _validate_integrity(staged)
        _validate_core_schema(staged)
        staged_engine = create_engine(f"sqlite:///{staged.as_posix()}",
                                      connect_args={"timeout": 30})
        try:
            # Existing migrations upgrade this disposable copy. The selected
            # backup itself remains untouched until a confirmed restore.
            initialize_database(bind=staged_engine)
            _validate_current_schema(staged_engine)
        except Exception as exc:
            if isinstance(exc, BackupValidationError):
                raise
            raise BackupValidationError("Backup schema is incompatible") from None
        finally:
            staged_engine.dispose()
        _validate_integrity(staged)
        result = _summary(staged)
    result["backup_created_at"] = _known_backup_time(source_path)
    return result


def restore_database(source: str | Path, *, database_path: str | Path = DB_PATH,
                     bind: Engine = application_engine,
                     pre_restore_backup_path: str | Path | None = None) -> dict:
    """Restore a compatible backup while offline, rolling back on any failure.

    A separate staged copy is validated and migrated first. A consistent backup
    of the current database is then required before using SQLite's backup API to
    restore. If writing or verifying the new state fails, the safety backup is
    restored before the error is reported.
    """
    source_path = Path(source).expanduser().resolve()
    target_path = Path(database_path).expanduser().resolve()
    actual_database = Path(bind.url.database).expanduser().resolve() if bind.url.database else None
    if actual_database != target_path:
        raise ValueError("Database path does not match the supplied SQLite engine")
    if source_path == target_path:
        raise BackupValidationError("The live database cannot be used as its own backup")

    with tempfile.TemporaryDirectory(prefix="budget-restore-") as temporary_directory:
        staged = Path(temporary_directory) / "validated.sqlite3"
        _check_source_file(source_path)
        _copy_database(source_path, staged)
        _validate_integrity(staged)
        _validate_core_schema(staged)
        staged_engine = create_engine(f"sqlite:///{staged.as_posix()}",
                                      connect_args={"timeout": 30})
        try:
            initialize_database(bind=staged_engine)
            _validate_current_schema(staged_engine)
        except Exception:
            raise BackupValidationError("Backup schema is incompatible") from None
        finally:
            staged_engine.dispose()
        _validate_integrity(staged)
        summary = _summary(staged)

        if pre_restore_backup_path is None:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            pre_restore_backup_path = target_path.with_name(
                f"{target_path.stem}.before-restore-{stamp}.sqlite3")
        pre_restore = Path(pre_restore_backup_path).expanduser().resolve()
        if pre_restore == target_path or pre_restore == source_path:
            raise ValueError("Pre-restoration backup must use a separate file")
        if pre_restore.exists():
            raise ValueError("Pre-restoration backup path already exists")

        from app.services.data_management import backup_database
        try:
            backup_database(pre_restore, bind=bind)
        except Exception:
            try:
                pre_restore.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        bind.dispose()
        try:
            _replace_database(staged, target_path)
            _validate_integrity(target_path)
            check_engine = create_engine(f"sqlite:///{target_path.as_posix()}",
                                         connect_args={"timeout": 30})
            try:
                _validate_current_schema(check_engine)
            finally:
                check_engine.dispose()
        except Exception:
            try:
                _replace_database(pre_restore, target_path)
                _validate_integrity(pre_restore)
            except Exception:
                bind.dispose()
                raise RuntimeError(
                    "Restore failed and automatic recovery failed; preserve the database and safety backup") from None
            finally:
                bind.dispose()
            raise RuntimeError("Restore failed; the pre-restoration database was recovered") from None
        finally:
            bind.dispose()

    summary["pre_restore_backup"] = pre_restore
    return summary


def _check_source_file(path: Path) -> None:
    if not path.is_file():
        raise BackupValidationError("Backup file was not found")
    try:
        size = path.stat().st_size
    except OSError:
        raise BackupValidationError("Backup file cannot be read") from None
    if size == 0 or size > MAX_BACKUP_SIZE_BYTES:
        raise BackupValidationError("Backup file size is invalid")


def _validate_integrity(path: Path) -> None:
    try:
        with closing(sqlite3.connect(path, timeout=30)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.DatabaseError:
        raise BackupValidationError("File is not a readable SQLite database") from None
    if integrity != [("ok",)] or foreign_keys:
        raise BackupValidationError("SQLite integrity or foreign key check failed")


def _validate_core_schema(path: Path) -> None:
    try:
        with closing(sqlite3.connect(path)) as connection:
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not set(_CORE_COLUMNS).issubset(tables):
                raise BackupValidationError("Database is not a BudgetApp database")
            for table, required in _CORE_COLUMNS.items():
                columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
                if not required.issubset(columns):
                    raise BackupValidationError("Database schema is not supported")
    except sqlite3.DatabaseError:
        raise BackupValidationError("Database schema cannot be read") from None


def _validate_current_schema(bind: Engine) -> None:
    inspector = inspect(bind)
    missing_tables = set(Base.metadata.tables) - set(inspector.get_table_names())
    if missing_tables:
        raise BackupValidationError("Database schema is incomplete")
    for table_name, table in Base.metadata.tables.items():
        actual = {column["name"] for column in inspector.get_columns(table_name)}
        if {column.name for column in table.columns} - actual:
            raise BackupValidationError("Database schema is incompatible with this application")


def _copy_database(source: Path, destination: Path) -> None:
    try:
        with closing(sqlite3.connect(source, timeout=30)) as source_db, \
                closing(sqlite3.connect(destination, timeout=30)) as target_db:
            source_db.backup(target_db)
            target_db.commit()
    except sqlite3.DatabaseError:
        raise BackupValidationError("Backup file could not be copied safely") from None


def _replace_database(source: Path, destination: Path) -> None:
    """Restore pages through SQLite, checkpointing and closing every connection."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source, timeout=30)) as source_db, \
            closing(sqlite3.connect(destination, timeout=30)) as target_db:
        target_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        target_db.execute("PRAGMA journal_mode=DELETE")
        source_db.backup(target_db)
        target_db.commit()
        integrity = target_db.execute("PRAGMA integrity_check").fetchall()
        foreign_keys = target_db.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != [("ok",)] or foreign_keys:
            raise sqlite3.DatabaseError("restored database failed validation")
        target_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _summary(path: Path) -> dict:
    with closing(sqlite3.connect(path)) as connection:
        transactions = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        categories = connection.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        latest = connection.execute("SELECT MAX(date) FROM transactions").fetchone()[0]
        settings_table = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='budget_settings'").fetchone()
        budget_status = "not configured"
        if settings_table:
            columns = {row[1] for row in connection.execute('PRAGMA table_info("budget_settings")')}
            if "budget_status" in columns:
                row = connection.execute("SELECT budget_status FROM budget_settings WHERE id=1").fetchone()
                budget_status = row[0] if row else "not configured"
        return {"transaction_count": transactions, "category_count": categories,
                "budget_status": budget_status, "most_recent_transaction_date": latest}


def _known_backup_time(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return None


def _backup_reason(name: str, stem: str) -> str:
    suffix = name[len(stem) + 1:-len(".sqlite3")]
    labels = {
        "backup": "Manual or scheduled backup",
        "before-transaction-clear": "Before transaction clear",
        "before-budget-reset": "Before budget reset",
        "before-preference-clear": "Before preference clear",
        "before-factory-reset": "Before factory reset",
        "before-restore": "Before database restoration",
        "before_biweekly_budget_migration": "Before schema migration",
    }
    for prefix, label in labels.items():
        if suffix == prefix or suffix.startswith(prefix + "-"):
            return label
    return "Database backup"
