import re

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Category, CategoryPreference


_IGNORED_WORDS = {"a", "an", "the", "bought", "buy", "purchase", "purchased", "spent", "for"}


def normalize_description(description: str) -> str:
    words = re.findall(r"[a-z0-9]+", description.casefold())
    normalized = []
    for word in words:
        if word in _IGNORED_WORDS:
            continue
        if word == "legos":
            word = "lego"
        normalized.append(word)
    return " ".join(normalized)


def get_category_preference(description: str) -> dict | None:
    normalized = normalize_description(description)
    if not normalized:
        return None
    with SessionLocal() as session:
        preference = session.scalar(select(CategoryPreference).where(
            CategoryPreference.normalized_description == normalized))
        if preference is None or session.get(Category, preference.category_id) is None:
            return None
        return {"id": preference.id, "normalized_description": preference.normalized_description,
                "category_id": preference.category_id, "usage_count": preference.usage_count}


def get_category_preferences() -> list[dict]:
    with SessionLocal() as session:
        rows = session.scalars(select(CategoryPreference).join(Category).where(
            Category.name != "Uncategorized")).all()
        return [{"id": row.id, "normalized_description": row.normalized_description,
                 "category_id": row.category_id, "usage_count": row.usage_count} for row in rows]


def set_category_preference(description: str, category_id: int) -> int:
    """Store an explicit user-confirmed or corrected association, never an AI guess."""
    normalized = normalize_description(description)
    if not normalized:
        raise ValueError("Description must contain searchable text")
    with SessionLocal() as session:
        category = session.get(Category, category_id)
        if category is None:
            raise ValueError("Invalid category ID")
        if category.name == "Uncategorized":
            raise ValueError("Uncategorized preferences are not stored")
        preference = session.scalar(select(CategoryPreference).where(
            CategoryPreference.normalized_description == normalized))
        if preference is None:
            preference = CategoryPreference(normalized_description=normalized, category_id=category_id)
            session.add(preference)
        else:
            preference.category_id = category_id
            preference.usage_count += 1
        session.commit()
        return preference.id


def delete_category_preference(preference_id: int) -> bool:
    with SessionLocal() as session:
        preference = session.get(CategoryPreference, preference_id)
        if preference is None:
            return False
        session.delete(preference)
        session.commit()
        return True
