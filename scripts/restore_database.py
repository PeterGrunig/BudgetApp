"""Validate and restore a BudgetApp SQLite backup while app services are stopped."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.database_restore import (BackupValidationError, inspect_database_backup,
                                           restore_database)


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely restore a BudgetApp SQLite backup offline")
    parser.add_argument("backup_file", type=Path, help="Path to a BudgetApp .sqlite3 backup")
    arguments = parser.parse_args()
    try:
        preview = inspect_database_backup(arguments.backup_file)
    except (BackupValidationError, OSError) as exc:
        print(f"Backup validation failed: {exc}", file=sys.stderr)
        return 1

    print("Restore preview")
    print(f"Backup: {arguments.backup_file.name}")
    print(f"Backup creation date: {preview['backup_created_at'] or 'unknown'}")
    print(f"Transactions: {preview['transaction_count']}")
    print(f"Categories: {preview['category_count']}")
    print(f"Budget status: {preview['budget_status']}")
    print(f"Most recent transaction date: {preview['most_recent_transaction_date'] or 'none'}")
    print("Current financial data will be replaced by the state contained in this backup.")
    print("Verify both the Telegram bot and dashboard are stopped before continuing.")
    try:
        confirmation = input('Type RESTORE to continue: ')
    except (EOFError, KeyboardInterrupt):
        print("Restore cancelled.")
        return 2
    if confirmation != "RESTORE":
        print("Restore cancelled.")
        return 2

    try:
        result = restore_database(arguments.backup_file)
    except (BackupValidationError, OSError, ValueError, RuntimeError) as exc:
        print(f"Database restoration failed: {exc}", file=sys.stderr)
        return 1
    print("Database restored and verified.")
    print(f"Pre-restoration safety backup: {result['pre_restore_backup'].name}")
    print("Restart the Telegram bot and dashboard to reopen database connections.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
