"""Small local health checks and a filesystem Telegram heartbeat."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import DB_PATH, engine

HEARTBEAT_INTERVAL_SECONDS = 60
HEARTBEAT_STALE_AFTER_SECONDS = 180


def database_ready(bind=engine) -> bool:
    """Return whether a read-only query can reach the database."""
    try:
        with bind.connect() as connection:
            return connection.execute(text("SELECT 1")).scalar_one() == 1
    except SQLAlchemyError:
        return False


def _heartbeat_path() -> Path:
    return DB_PATH.with_name(f"{DB_PATH.stem}.telegram-heartbeat")


def record_telegram_heartbeat(path: Path | None = None,
                              now: datetime | None = None) -> datetime:
    """Atomically save an UTC timestamp without storing bot or user details."""
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    stamp = stamp.astimezone(timezone.utc)
    target = path or _heartbeat_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(stamp.isoformat(), encoding="ascii")
    os.replace(temporary, target)
    return stamp


def get_telegram_heartbeat(path: Path | None = None,
                           now: datetime | None = None) -> dict:
    """Report healthy only for a parseable, recent bot heartbeat."""
    target = path or _heartbeat_path()
    try:
        stamp = datetime.fromisoformat(target.read_text(encoding="ascii").strip())
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        stamp = stamp.astimezone(timezone.utc)
    except (OSError, ValueError, UnicodeError):
        return {"status": "unknown", "last_heartbeat": None}
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    age = current.astimezone(timezone.utc) - stamp
    healthy = timedelta(0) <= age <= timedelta(seconds=HEARTBEAT_STALE_AFTER_SECONDS)
    return {"status": "healthy" if healthy else "stale",
            "last_heartbeat": stamp.isoformat()}
