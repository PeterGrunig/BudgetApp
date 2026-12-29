from datetime import date
from app.models import BudgetSettings

import pytest

from app.services.categories import (add_category, delete_category, get_categories,
                                 get_category, get_category_by_name, rename_category)
from app.services.budgets import (ensure_periods_initialized, get_category_budgets,
    get_category_remaining, get_period_allocation, initialize_budget_configuration,
    set_category_budget, set_period_allocation)
from app.services.category_preferences import (get_category_preferences,
    set_category_preference)
from app.services.transactions import (add_transaction, delete_transaction, get_monthly_total,
                                   get_spending_by_category, get_transaction,
                                   get_transactions, get_transactions_by_month, delete_transaction_by_undo_token,
                                   update_transaction)


def test_category_functions(db):
    cid = add_category("Food")
    assert get_category(cid) == {"id": cid, "name": "Food", "description": ""}
    assert get_category_by_name("Food") == {"id": cid, "name": "Food", "description": ""}
    assert get_category_by_name("Missing") is None
    assert get_categories() == [{"id": cid, "name": "Food", "description": ""}]
    assert rename_category(cid, "Dining") is True
    assert get_category(cid)["name"] == "Dining"
    assert rename_category(999, "Nope") is False
    assert delete_category(cid) is True
    assert delete_category(cid) is False
    assert get_category(cid) is None


def test_category_creation_does_not_implicitly_configure_budget(db):
    from app.services.budgets import update_budget_settings
    update_budget_settings()
    with db.begin() as session:
        session.get(BudgetSettings, 1).auto_seed_defaults = False
    cid = add_category("No default")
    assert all(item["category_id"] != cid for item in get_category_budgets())


def test_delete_category_archives_financial_history_without_rewriting(db):
    uncategorized_id = add_category("Uncategorized")
    food_id = add_category("Food")
    initialize_budget_configuration()
    period = ensure_periods_initialized(date(2026, 1, 3))[0]
    set_category_budget(food_id, 3000)
    set_period_allocation(period["start_date"], food_id, 5000)
    set_period_allocation(period["start_date"], uncategorized_id, 2000)
    transaction_id = add_transaction(2500, "Lunch", food_id, date(2026, 1, 3))
    set_category_preference("lunch", food_id)

    assert delete_category(food_id) is True

    assert get_category(food_id)["name"] == "Food"
    assert food_id not in {row["id"] for row in get_categories()}
    assert get_transaction(transaction_id)["category_id"] == food_id
    assert get_category_preferences() == []
    assert get_period_allocation(period, food_id) == 5000
    assert get_category_remaining(food_id, period) == 2500


def test_uncategorized_category_cannot_be_deleted(db):
    uncategorized_id = add_category("Uncategorized")
    with pytest.raises(ValueError, match="System categories"):
        delete_category(uncategorized_id)


def test_add_get_delete_transaction(db):
    cid = add_category("Food")
    tid = add_transaction(1250, "Lunch", cid, date(2026, 3, 2), original_message="lunch")
    tx = get_transaction(tid)
    assert tx["amount_cents"] == 1250
    assert tx["description"] == "Lunch"
    assert tx["date"] == "2026-03-02"
    assert tx["type"] == "expense"
    assert tx["original_message"] == "lunch"
    assert tx["created_at"]
    assert get_transactions() == [tx]
    assert delete_transaction(tid) is True
    assert delete_transaction(tid) is False
    assert get_transaction(tid) is None
    assert get_transactions() == []


def test_undo_token_cannot_target_reused_transaction_id(db):
    category_id = add_category("Food")
    old_id = add_transaction(100, "Old purchase", category_id, date(2026, 1, 1))
    old_token = get_transaction(old_id)["undo_token"]
    assert len(old_token) == 32
    assert delete_transaction_by_undo_token(old_token)
    new_id = add_transaction(200, "New purchase", category_id, date(2026, 1, 2))
    new_token = get_transaction(new_id)["undo_token"]
    assert new_id == old_id  # SQLite may reuse an integer primary key.
    assert new_token != old_token
    assert delete_transaction_by_undo_token(old_token) is False
    assert get_transaction(new_id)["description"] == "New purchase"


@pytest.mark.parametrize("amount,category", [(0, 1), (100, 999)])
def test_add_transaction_rejects_invalid_data(db, amount, category):
    if category != 999:
        add_category("Food")
    with pytest.raises(ValueError):
        add_transaction(amount, "Bad", category, date(2026, 2, 11))


def test_update_transaction(db):
    first = add_category("Food")
    second = add_category("Home")
    tid = add_transaction(100, "Old", first, date(2026, 3, 1))
    assert update_transaction(tid, 250, "New", second, date(2026, 3, 4), "income")
    tx = get_transaction(tid)
    assert (tx["amount_cents"], tx["description"], tx["category_id"], tx["date"], tx["type"]) == (
        250, "New", second, "2026-03-04", "income")
    assert update_transaction(999, description="none") is False
    with pytest.raises(ValueError):
        update_transaction(tid, amount_cents=0)
    with pytest.raises(ValueError):
        update_transaction(tid, category_id=999)


def test_monthly_queries(db):
    food = add_category("Food")
    home = add_category("Home")
    add_transaction(100, "Jan", food, date(2026, 1, 31))
    add_transaction(250, "Feb food", food, date(2026, 2, 1))
    add_transaction(500, "Feb home", home, date(2026, 2, 28))
    add_transaction(900, "Income", home, date(2026, 2, 15), "income")
    assert [tx["description"] for tx in get_transactions_by_month(2026, 2)] == [
        "Feb food", "Income", "Feb home"]
    assert get_monthly_total(2026, 2) == 750
    assert get_spending_by_category(2026, 2) == {"Food": 250, "Home": 500}
    assert get_transactions_by_month(2026, 3) == []
    with pytest.raises(ValueError):
        get_transactions_by_month(2026, 13)


def test_monthly_dashboard_summary(db):
    from app.services.transactions import get_monthly_summary
    food = add_category("Food", color="#123456")
    add_transaction(800, "Lunch", food, date(2026, 2, 10))
    add_transaction(5000, "Pay", food, date(2026, 2, 11), "income")
    add_transaction(200, "Snack", food, date(2026, 2, 10))
    summary = get_monthly_summary(2026, 2)
    assert summary["income_cents"] == 5000
    assert summary["expense_cents"] == 1000
    assert summary["remaining_cents"] == 4000
    assert summary["savings_rate"] == 80
    assert summary["category_totals"][0]["amount_cents"] == 1000
    assert summary["daily_totals"] == [("2026-02-10", 1000)]
    assert get_monthly_summary(2026, 3)["savings_rate"] is None
