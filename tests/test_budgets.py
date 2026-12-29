from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import BudgetPeriod, BudgetAllocation, Category
from app.services.categories import add_category
from app.services.transactions import add_transaction, update_transaction, delete_transaction
from app.services.budgets import (DEFAULT_ALLOCATION_CENTS, ensure_periods_initialized,
    get_budget_history, get_budget_settings, get_category_budgets,
    get_category_remaining, get_category_rollover, get_category_spending,
    get_current_period, get_next_period, get_period_allocation, get_period_for_date,
    get_period_summary, get_previous_period, initialize_budget_configuration,
    set_category_budget, set_period_allocation, update_budget_settings)


def test_period_boundaries_and_calendar_spans(db, monkeypatch):
    monkeypatch.setenv("BUDGET_ANCHOR_DATE", "2024-02-23")
    monkeypatch.setenv("BUDGET_TRACKING_START_DATE", "2024-02-23")
    add_category("Groceries")
    initialize_budget_configuration()
    assert get_period_for_date(date(2024, 2, 23))["end_date"] == date(2024, 3, 8)
    assert get_period_for_date(date(2024, 3, 7))["start_date"] == date(2024, 2, 23)
    assert get_period_for_date(date(2024, 3, 8))["start_date"] == date(2024, 3, 8)
    anchor = date(2024, 2, 23)
    dec_31 = date(2024, 12, 31)
    expected = anchor + timedelta(days=((dec_31 - anchor).days // 14) * 14)
    assert get_period_for_date(dec_31)["start_date"] == expected
    assert get_budget_settings()["period_days"] == 14


def test_initial_allocations_and_income_exclusion(db):
    groceries = add_category("Groceries")
    uncategorized = add_category("Uncategorized")
    income = add_category("Income")
    budgets = get_category_budgets()
    assert {row["category_id"] for row in budgets} == {groceries, uncategorized}
    assert all(row["allocation_cents"] == DEFAULT_ALLOCATION_CENTS for row in budgets)
    set_category_budget(groceries, 1234)
    initialize_budget_configuration()
    assert next(row for row in get_category_budgets() if row["category_id"] == groceries)["allocation_cents"] == 1234
    with pytest.raises(ValueError):
        set_category_budget(income, 10000)


def test_positive_rollover_and_multiple_periods(db):
    category_id = add_category("Groceries")
    first, second, third = ensure_periods_initialized(date(2026, 1, 30))
    add_transaction(2500, "First period", category_id, date(2026, 1, 5))
    add_transaction(5000, "Second period", category_id, date(2026, 1, 20))
    summary = get_period_summary(second)
    row = summary["categories"][0]
    assert row["base_allocation_cents"] == 10000
    assert row["rollover_cents"] == 7500
    assert row["available_cents"] == 17500
    assert row["spending_cents"] == 5000
    assert row["remaining_cents"] == 12500
    assert get_category_rollover(category_id, third) == 12500
    assert get_category_remaining(category_id, third) == 22500


def test_negative_rollover_and_period_without_spending(db):
    category_id = add_category("Dining out")
    add_transaction(12500, "Over budget", category_id, date(2026, 1, 3))
    first, second = ensure_periods_initialized(date(2026, 1, 20))
    assert get_category_remaining(category_id, first) == -2500
    assert get_category_rollover(category_id, second) == -2500
    assert get_category_remaining(category_id, second) == 7500
    assert get_category_spending(category_id, second) == 0


def test_skipped_periods_are_created_once_in_order(db):
    add_category("Groceries")
    periods = ensure_periods_initialized(date(2026, 3, 1))
    assert [item["start_date"] for item in periods] == [
        date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30),
        date(2026, 2, 13), date(2026, 2, 27)]
    assert ensure_periods_initialized(date(2026, 3, 1)) == periods
    with db() as session:
        assert len(session.scalars(select(BudgetPeriod)).all()) == 5
        assert len(session.scalars(select(BudgetAllocation)).all()) == 5
    assert get_previous_period(periods[-1])["start_date"] == date(2026, 2, 13)
    assert get_next_period(periods[-1])["start_date"] == date(2026, 3, 13)


def test_spending_edits_deletes_and_reassignment_recalculate_rollover(db):
    food = add_category("Groceries")
    home = add_category("Housing")
    first, second = ensure_periods_initialized(date(2026, 1, 20))
    tx_id = add_transaction(3000, "Purchase", food, date(2026, 1, 4))
    assert get_category_rollover(food, second) == 7000
    assert update_transaction(tx_id, amount_cents=5000, category_id=home)
    assert get_category_rollover(food, second) == 10000
    assert get_category_rollover(home, second) == 5000
    assert delete_transaction(tx_id)
    assert get_category_rollover(home, second) == 10000


def test_income_and_pre_tracking_transactions_are_excluded(db):
    food = add_category("Groceries")
    add_category("Income")
    update_budget_settings(anchor_date=date(2026, 1, 2), tracking_start_date=date(2026, 1, 16))
    add_transaction(9000, "Old purchase", food, date(2026, 1, 10))
    add_transaction(40000, "Income", food, date(2026, 1, 17), "income")
    period = ensure_periods_initialized(date(2026, 1, 17))[0]
    assert period["start_date"] == date(2026, 1, 16)
    assert get_category_spending(food, period) == 0
    assert get_category_rollover(food, period) == 0
    with pytest.raises(ValueError):
        get_period_for_date(date(2026, 1, 15))


def test_default_changes_and_period_override_preserve_history(db):
    food = add_category("Groceries")
    first, second = ensure_periods_initialized(date(2026, 1, 20))
    assert set_period_allocation(first["start_date"], food, 0) == 0
    assert get_period_allocation(first, food) == 0
    set_category_budget(food, 15000)
    later = ensure_periods_initialized(date(2026, 2, 1))[-1]
    assert get_period_allocation(first, food) == 0
    assert get_period_allocation(second, food) == 10000
    assert get_period_allocation(later, food) == 15000
    assert get_category_remaining(food, first) == 0
    with pytest.raises(ValueError):
        set_category_budget(food, -1)
    with pytest.raises(ValueError):
        set_period_allocation(later["start_date"], food, -1)


def test_settings_anchor_is_protected_after_periods_begin(db):
    add_category("Groceries")
    ensure_periods_initialized(date(2026, 1, 3))
    with pytest.raises(ValueError, match="cannot change"):
        update_budget_settings(anchor_date=date(2026, 1, 16))
    assert get_budget_settings()["anchor_date"] == date(2026, 1, 2)
