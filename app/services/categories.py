from app.database import SessionLocal
from app.models import (BudgetAllocation, Category, CategoryBudget,
                        CategoryPreference, Transaction)
from sqlalchemy import delete, select, update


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
            select(Category)
        ).all()

        return [
            {
                "id": cat.id,
                "name": cat.name,
                "description": cat.description,
            }
            for cat in categories
        ]


def rename_category(category_id: int, name: str, description: str | None = None) -> bool:
    with SessionLocal() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category:
            category.name = name
            if description is not None:
                category.description = description
            session.commit()
            return True
        else:
            return False


def delete_category(category_id: int) -> bool:
    """Delete a category without discarding its transactions or budget history.

    Transactions and saved allocations move into Uncategorized. That reserved
    category cannot itself be deleted.
    """
    with SessionLocal.begin() as session:
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )
        if category is None:
            return False

        if category.name.casefold() == "uncategorized":
            raise ValueError("The Uncategorized category cannot be deleted")

        uncategorized = session.scalar(
            select(Category).where(Category.name.ilike("uncategorized"))
        )
        if uncategorized is None:
            uncategorized = Category(
                name="Uncategorized",
                description=CATEGORY_DESCRIPTIONS["Uncategorized"],
            )
            session.add(uncategorized)
            session.flush()

        session.execute(update(Transaction).where(
            Transaction.category_id == category_id
        ).values(category_id=uncategorized.id))
        session.execute(delete(CategoryPreference).where(
            CategoryPreference.category_id == category_id
        ))

        source_budget = session.scalar(
            select(CategoryBudget).where(CategoryBudget.category_id == category_id)
        )
        target_budget = session.scalar(
            select(CategoryBudget).where(CategoryBudget.category_id == uncategorized.id)
        )
        if source_budget is not None:
            if target_budget is None:
                source_budget.category_id = uncategorized.id
            else:
                target_budget.allocation_cents += source_budget.allocation_cents
                target_budget.active = target_budget.active or source_budget.active
                session.delete(source_budget)

        source_allocations = session.scalars(
            select(BudgetAllocation).where(BudgetAllocation.category_id == category_id)
        ).all()
        for source_allocation in source_allocations:
            target_allocation = session.scalar(
                select(BudgetAllocation).where(
                    BudgetAllocation.period_id == source_allocation.period_id,
                    BudgetAllocation.category_id == uncategorized.id,
                )
            )
            if target_allocation is None:
                source_allocation.category_id = uncategorized.id
            else:
                target_allocation.allocation_cents += source_allocation.allocation_cents
                session.delete(source_allocation)

        session.delete(category)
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
