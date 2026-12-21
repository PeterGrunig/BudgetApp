from sqlalchemy import select

from app.database import Base, engine, SessionLocal
from app.models import Category, Transaction


Base.metadata.create_all(engine)

categories = [
    "Groceries",
    "Dining out",
    "Transportation",
    "Housing",
    "Utilities",
    "Education",
    "Hobbies",
    "Entertainment",
    "Shopping",
    "Health",
    "Income",
    "Uncategorized",
]

with SessionLocal() as session:
    for name in categories:
        existing = session.scalar(
            select(Category).where(Category.name == name)
        )

        if existing is None:
            session.add(Category(name=name))

    session.commit()

print("Database initialized successfully!")