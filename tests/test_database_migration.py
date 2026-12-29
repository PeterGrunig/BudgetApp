from sqlalchemy import create_engine, text, select
from sqlalchemy.orm import sessionmaker

from app.database import initialize_database
from app.models import Category, Transaction


def test_category_description_migration_preserves_ids_and_transactions(monkeypatch, file_engine):
    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    engine = file_engine
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE categories (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL UNIQUE, color VARCHAR(7) NOT NULL DEFAULT '#64748b')"))
        connection.execute(text("CREATE TABLE transactions (id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL, amount_cents INTEGER NOT NULL, description VARCHAR(255) NOT NULL, date DATE NOT NULL, type VARCHAR(10) NOT NULL, original_message TEXT, created_at DATETIME NOT NULL, FOREIGN KEY(category_id) REFERENCES categories(id))"))
        connection.execute(text("INSERT INTO categories (id, name) VALUES (17, 'Groceries'), (29, 'Custom')"))
        connection.execute(text("UPDATE categories SET color = '#123456' WHERE id = 17"))
        connection.execute(text("INSERT INTO transactions VALUES (8, 17, 4500, 'groceries', '2026-12-22', 'expense', NULL, '2026-12-22 12:00:00')"))

    initialize_database(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        categories = session.scalars(select(Category).order_by(Category.id)).all()
        transaction = session.get(Transaction, 8)
        assert [(category.id, category.name) for category in categories] == [(17, "Groceries"), (29, "Custom")]
        assert "consumption at home" in categories[0].description
        assert categories[0].color == "#123456"
        assert transaction.amount_cents == 4500
        assert transaction.category_id == 17
        assert len(transaction.undo_token) == 32
    engine.dispose()


def test_migration_does_not_overwrite_custom_description(monkeypatch, file_engine):
    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    engine = file_engine
    from app.database import Base
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO categories (name, description, color) VALUES ('Groceries', 'My custom notes', '#64748b')"))
    initialize_database(engine)
    with sessionmaker(bind=engine)() as session:
        category = session.scalar(select(Category).where(Category.name == "Groceries"))
        assert category.description == "My custom notes"
    engine.dispose()


def test_existing_budget_settings_gain_funding_fields(monkeypatch, file_engine):
    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    engine = file_engine
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE budget_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                anchor_date DATE NOT NULL,
                tracking_start_date DATE NOT NULL,
                timezone_name VARCHAR(64) NOT NULL,
                period_days INTEGER NOT NULL CHECK (period_days = 14)
            )
        """))
        connection.execute(text("""INSERT INTO budget_settings
            (id, anchor_date, tracking_start_date, timezone_name, period_days)
            VALUES (1, '2026-01-02', '2026-01-02', 'UTC', 14)"""))

    initialize_database(engine)

    with engine.connect() as connection:
        columns = {row[1] for row in connection.execute(text("PRAGMA table_info(budget_settings)"))}
        values = connection.execute(text(
            "SELECT opening_unallocated_cents, auto_seed_defaults FROM budget_settings WHERE id = 1"
        )).one()
    assert {"opening_unallocated_cents", "auto_seed_defaults"} <= columns
    assert values == (0, 0)
    engine.dispose()


def test_budget_schema_migration_backs_up_existing_sqlite_database(monkeypatch):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    monkeypatch.setenv("BUDGET_TIMEZONE", "UTC")
    with TemporaryDirectory(dir=Path.cwd()) as temporary_directory:
        db_path = Path(temporary_directory) / "existing.sqlite3"
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE categories (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL UNIQUE, color VARCHAR(7) NOT NULL DEFAULT '#64748b')"))
            connection.execute(text("INSERT INTO categories (id, name) VALUES (23, 'Groceries')"))
        import app.database as database
        monkeypatch.setattr(database, "engine", engine)
        monkeypatch.setattr(database, "DB_PATH", db_path)
        initialize_database(bind=engine)
        backup = db_path.with_suffix(".before_biweekly_budget_migration.sqlite3")
        assert backup.exists()
        backup_engine = create_engine(f"sqlite:///{backup.as_posix()}")
        with backup_engine.connect() as connection:
            names = {row[0] for row in connection.execute(text("SELECT name FROM categories"))}
            tables = {row[0] for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
            assert "Groceries" in names
            assert "budget_settings" not in tables
        backup_engine.dispose()
        with sessionmaker(bind=engine)() as session:
            assert session.get(Category, 23).name == "Groceries"
        engine.dispose()
