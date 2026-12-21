from datetime import date
from app.database import SessionLocal
from app.models import Transaction, Category
from sqlalchemy import select


def add_category(name: str) -> int:
    with SessionLocal() as session:
        category = Category(name=name)
        session.add(category)
        session.commit()
        return category.id


def get_category(category_id: int) -> dict | None:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category:
            return {
                "id": category.id,
                "name": category.name,
            }
        else:
            return None


def get_category_by_name(name: str) -> dict | None:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.name == name)
        )
        if category:
            return {
                "id": category.id,
                "name": category.name,
            }
        else:
            return None


def get_categories() -> list[dict]:
    with SessionLocal() as session:
        categories = session.scalars(
            select(Category)
        ).all()

        return [
            {
                "id": cat.id,
                "name": cat.name,
            }
            for cat in categories
        ]


def rename_category(category_id: int, name: str) -> bool:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category:
            category.name = name
            session.commit()
            return True
        else:
            return False


def delete_category(category_id: int) -> bool:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category:
            session.delete(category)
            session.commit()
            return True
        else:
            return False