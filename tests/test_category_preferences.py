import pytest

from app.services.categories import add_category
from app.services.category_preferences import (delete_category_preference,
    get_category_preference, get_category_preferences, normalize_description,
    set_category_preference)


def test_normalization_and_persistent_category_preference(db):
    hobby = add_category("Hobbies")
    assert normalize_description("  Bought   LEGOs! ") == "lego"
    pref_id = set_category_preference("LEGO", hobby)
    assert get_category_preference("Legos") == {
        "id": pref_id, "normalized_description": "lego", "category_id": hobby, "usage_count": 1}
    assert get_category_preferences()[0]["category_id"] == hobby


def test_explicit_correction_updates_one_preference(db):
    hobby = add_category("Hobbies")
    education = add_category("Education")
    pref_id = set_category_preference("STM32", hobby)
    assert set_category_preference(" stm32 ", education) == pref_id
    result = get_category_preference("STM32")
    assert result["category_id"] == education
    assert result["usage_count"] == 2


def test_preference_rejects_invalid_and_uncategorized_categories(db):
    uncategorized = add_category("Uncategorized")
    with pytest.raises(ValueError):
        set_category_preference("unknown item", uncategorized)
    with pytest.raises(ValueError):
        set_category_preference("unknown item", 999)
    assert delete_category_preference(999) is False
