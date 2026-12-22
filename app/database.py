from pathlib import Path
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


SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


def initialize_database(bind=engine) -> None:
    """Create new tables and add safe, non-destructive columns to existing tables."""
    from app import models  # noqa: F401

    Base.metadata.create_all(bind)
    columns = {column["name"] for column in inspect(bind).get_columns("categories")}
    if "description" not in columns:
        with bind.begin() as connection:
            connection.execute(text("ALTER TABLE categories ADD COLUMN description TEXT NOT NULL DEFAULT ''"))
    from app.services.categories import CATEGORY_DESCRIPTIONS
    with bind.begin() as connection:
        for name, description in CATEGORY_DESCRIPTIONS.items():
            connection.execute(text(
                "UPDATE categories SET description = :description WHERE name = :name AND (description IS NULL OR trim(description) = '')"
            ), {"name": name, "description": description})
