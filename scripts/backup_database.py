"""Create a consistent SQLite backup of the configured BudgetApp database."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.data_management import backup_database


def main() -> int:
    try:
        backup_path = backup_database()
    except Exception as exc:
        print(f"Database backup failed ({type(exc).__name__}).")
        return 1
    print(f"Database backup created: {backup_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
