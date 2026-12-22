from sqlalchemy import create_engine, text, select
from sqlalchemy.orm import sessionmaker

from app.database import initialize_database
from app.models import Category, Transaction


def test_category_description_migration_preserves_ids_and_transactions():
    engine = create_engine("sqlite://")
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
    engine.dispose()


def test_migration_does_not_overwrite_custom_description():
    engine = create_engine("sqlite://")
    from app.database import Base
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO categories (name, description, color) VALUES ('Groceries', 'My custom notes', '#64748b')"))
    initialize_database(engine)
    with sessionmaker(bind=engine)() as session:
        category = session.scalar(select(Category).where(Category.name == "Groceries"))
        assert category.description == "My custom notes"
    engine.dispose()
