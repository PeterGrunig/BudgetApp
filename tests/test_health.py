from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.exc import SQLAlchemyError
from fastapi.testclient import TestClient

from app.services import health
from app.web.server import create_app


def test_health_and_readiness_endpoints_are_minimal_and_safe(db, monkeypatch):
    client = TestClient(create_app(initialize=False))
    health_response = client.get("/health")
    assert health_response.status_code == 200
    assert health_response.json() == {"status": "ok"}
    assert health.database_ready(db.kw["bind"]) is True
    monkeypatch.setattr(health, "database_ready", lambda: True)
    ready = client.get("/ready")
    assert ready.status_code == 200 and ready.json() == {"status": "ready"}
    monkeypatch.setattr(health, "database_ready", lambda: False)
    unavailable = client.get("/ready")
    assert unavailable.status_code == 503
    assert unavailable.json() == {"status": "unavailable"}
    assert "secret" not in unavailable.text and "database" not in unavailable.text.lower()


def test_database_readiness_failure_does_not_expose_exception():
    class BrokenBind:
        def connect(self):
            raise SQLAlchemyError("secret database path and query details")

    assert health.database_ready(BrokenBind()) is False


def test_telegram_heartbeat_is_healthy_then_expires():
    now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        path = Path(temporary_directory) / "telegram-heartbeat"
        health.record_telegram_heartbeat(path=path, now=now)
        assert health.get_telegram_heartbeat(path=path, now=now) == {
            "status": "healthy", "last_heartbeat": now.isoformat()}
        stale = health.get_telegram_heartbeat(path=path,
            now=now + timedelta(seconds=health.HEARTBEAT_STALE_AFTER_SECONDS + 1))
        assert stale["status"] == "stale"
        assert stale["last_heartbeat"] == now.isoformat()
        assert health.get_telegram_heartbeat(path=Path(temporary_directory) / "missing", now=now) == {
            "status": "unknown", "last_heartbeat": None}
