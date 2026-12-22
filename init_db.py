from sqlalchemy import select

from app.database import initialize_database, SessionLocal
from app.models import Category, Transaction
from app.services.categories import CATEGORY_DESCRIPTIONS


initialize_database()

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
            session.add(Category(name=name, description=CATEGORY_DESCRIPTIONS.get(name, "")))

    session.commit()

print("Database initialized successfully!")
