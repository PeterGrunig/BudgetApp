from app.database import SessionLocal
from app.models import (BudgetAllocation, Category, CategoryBudget,
                        CategoryPreference, Transaction, BudgetSettings)
from sqlalchemy import delete, select


CATEGORY_DESCRIPTIONS = {
    "Groceries": "Food, beverages, and ingredients purchased for consumption at home, including grocery store purchases, produce, meat, snacks, frozen food, and meal preparation ingredients. Excludes restaurant meals and prepared food for immediate consumption.",
    "Dining out": "Prepared food and drinks from restaurants, fast-food establishments, coffee shops, cafeterias, and food delivery. Includes meals, takeout, coffee, tips, and delivery fees.",
    "Transportation": "Owning, operating, maintaining, or using transportation, including fuel, charging, parking, repairs, registration, car insurance, public transportation, and rideshare.",
    "Housing": "Direct costs of maintaining a place to live, including rent, mortgage payments, renter's insurance, housing fees, and residential maintenance.",
    "Utilities": "Recurring or usage-based household services, including electricity, natural gas, water, internet, phone, sewage, and garbage collection.",
    "Education": "Academic studies and professional learning, including tuition, textbooks, school supplies, course fees, lab materials, academic software, and required coursework equipment.",
    "Hobbies": "Recreational interests, creative activities, and personal projects, including LEGO, 3D printer supplies, hobby electronics, microcontrollers, Raspberry Pis, personal project tools, crafts, and model kits. Personal project equipment belongs here; school coursework belongs in Education.",
    "Entertainment": "Entertainment content and recreational events, including movies, concerts, sports tickets, streaming, music subscriptions, video games, and admission fees. Active hobby materials belong in Hobbies.",
    "Shopping": "General personal or household purchases that do not fit a more specific purpose category, including clothing, shoes, furniture, supplies, accessories, and merchandise.",
    "Health": "Physical and mental health costs, including medical and dental care, prescriptions, medication, medical supplies, gym memberships, and health services.",
    "Income": "Money received, including wages, paychecks, scholarships received as funds, freelance payments, bonuses, and earnings. Excludes transfers between the user's own accounts.",
    "Uncategorized": "Use only as a last resort when there is genuinely insufficient information to reasonably select any other category.",
}


def add_category(name: str, description: str | None = None, color: str = "#64748b") -> int:
    with SessionLocal() as session:
        category = Category(name=name, description=description if description is not None else CATEGORY_DESCRIPTIONS.get(name, ""), color=color)
        session.add(category)
        session.commit()
        settings = session.get(BudgetSettings, 1)
        if settings is not None and settings.auto_seed_defaults and name.casefold() != "income":
            session.add(CategoryBudget(category_id=category.id, allocation_cents=10_000, active=True))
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
                "description": category.description,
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
                "description": category.description,
            }
        else:
            return None


def get_categories() -> list[dict]:
    with SessionLocal() as session:
        categories = session.scalars(
            select(Category).where(Category.archived.is_(False))
        ).all()

        return [
            {
                "id": cat.id,
                "name": cat.name,
                "description": cat.description,
            }
            for cat in categories
        ]


def get_archived_categories() -> list[dict]:
    with SessionLocal() as session:
        rows = session.scalars(select(Category).where(Category.archived.is_(True)).order_by(Category.name)).all()
        return [{"id": item.id, "name": item.name, "description": item.description,
                 "color": item.color} for item in rows]


def rename_category(category_id: int, name: str, description: str | None = None) -> bool:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category:
            if category.name.casefold() in {"income", "uncategorized"} or name.strip().casefold() in {"income", "uncategorized"}:
                raise ValueError("System categories cannot be renamed")
            category.name = name
            if description is not None:
                category.description = description
            session.commit()
            return True
        else:
            return False


def delete_category(category_id: int) -> bool:
    """Hard-delete categories without history; archive categories with history."""
    with SessionLocal.begin() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category is None:
            return False

        if category.name.casefold() in {"income", "uncategorized"}:
            raise ValueError("System categories cannot be deleted")
        has_history = (session.scalar(select(Transaction.id).where(Transaction.category_id == category_id).limit(1))
            or session.scalar(select(BudgetAllocation.id).where(BudgetAllocation.category_id == category_id).limit(1)))
        if has_history:
            category.archived = True
            session.execute(delete(CategoryPreference).where(CategoryPreference.category_id == category_id))
            budget = session.scalar(select(CategoryBudget).where(CategoryBudget.category_id == category_id))
            if budget:
                budget.active = False
        else:
            session.execute(delete(CategoryPreference).where(CategoryPreference.category_id == category_id))
            session.execute(delete(CategoryBudget).where(CategoryBudget.category_id == category_id))
            session.delete(category)
        return True


def restore_category(category_id: int) -> bool:
    with SessionLocal.begin() as session:
        category = session.get(Category, category_id)
        if category is None:
            return False
        category.archived = False
        return True


def update_category_description(category_id: int, description: str) -> bool:
    with SessionLocal() as session:
        category = session.get(Category, category_id)
        if category is None:
            return False
        category.description = description.strip()
        session.commit()
        return True


def update_category_color(category_id: int, color: str) -> bool:
    if len(color) != 7 or not color.startswith("#") or any(c not in "0123456789abcdefABCDEF" for c in color[1:]):
        raise ValueError("Invalid category color")
    with SessionLocal() as session:
        category = session.get(Category, category_id)
        if category is None:
            return False
        category.color = color
        session.commit()
        return True
