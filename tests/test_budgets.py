from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import BudgetPeriod, BudgetAllocation, Category, BudgetSettings
from app.services.categories import add_category
from app.services.transactions import add_transaction, update_transaction, delete_transaction
from app.services.budgets import (DEFAULT_ALLOCATION_CENTS, ensure_periods_initialized,
    get_budget_history, get_budget_settings, get_category_budgets,
    get_category_remaining, get_category_rollover, get_category_spending,
    get_funding_history, get_funding_shortfall, get_next_period_planned_allocation,
    get_opening_unallocated_balance, get_period_funding_summary, get_period_income,
    get_period_unallocated_balance, get_total_new_category_allocations,
    get_total_remaining_category_balances, get_unbudgeted_expenses,
    get_current_period, get_next_period, get_period_allocation, get_period_for_date,
    get_period_summary, get_previous_period, initialize_budget_configuration,
    set_category_budget, set_period_allocation, update_budget_settings)


def test_period_boundaries_and_calendar_spans(db, monkeypatch):
    monkeypatch.setenv("BUDGET_ANCHOR_DATE", "2024-02-23")
    monkeypatch.setenv("BUDGET_TRACKING_START_DATE", "2024-02-23")
    add_category("Groceries")
    from app.services.budgets import update_budget_settings
    update_budget_settings(anchor_date=date(2024, 2, 23), tracking_start_date=date(2024, 2, 23))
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


def test_funding_envelope_reconciles_over_three_periods(db):
    groceries = add_category("Groceries")
    uncategorized = add_category("Uncategorized")
    unbudgeted = add_category("Unbudgeted")
    set_category_budget(uncategorized, DEFAULT_ALLOCATION_CENTS, active=False)
    set_category_budget(unbudgeted, 6000, active=False)
    first, second, third = ensure_periods_initialized(date(2026, 2, 11))

    add_transaction(20000, "First paycheck", groceries, date(2026, 1, 3), "income")
    add_transaction(30000, "Second paycheck", groceries, date(2026, 1, 10), "income")
    add_transaction(2500, "Groceries one", groceries, date(2026, 1, 5))
    add_transaction(1000, "Unbudgeted one", unbudgeted, date(2026, 1, 6))
    add_transaction(20000, "Next paycheck", groceries, date(2026, 1, 20), "income")
    add_transaction(9000, "Groceries two", groceries, date(2026, 1, 21))
    add_transaction(500, "Unbudgeted two", unbudgeted, date(2026, 1, 22))
    add_transaction(1000, "Groceries three", groceries, date(2026, 2, 1))
    add_transaction(2000, "Unbudgeted three", unbudgeted, date(2026, 2, 2))

    first_summary = get_period_funding_summary(first)
    second_summary = get_period_funding_summary(second)
    third_summary = get_period_funding_summary(third)
    assert (first_summary["income_cents"], first_summary["new_category_allocations_cents"],
            first_summary["unbudgeted_expenses_cents"], first_summary["unallocated_cents"]) == (
                50000, 10000, 1000, 39000)
    assert (second_summary["income_cents"], second_summary["new_category_allocations_cents"],
            second_summary["unbudgeted_expenses_cents"], second_summary["unallocated_cents"]) == (
                20000, 10000, 500, 48500)
    assert (third_summary["income_cents"], third_summary["new_category_allocations_cents"],
            third_summary["unbudgeted_expenses_cents"], third_summary["unallocated_cents"]) == (
                0, 10000, 2000, 36500)
    assert [item["reconciliation_difference_cents"] for item in
            (first_summary, second_summary, third_summary)] == [0, 0, 0]
    assert third_summary["total_remaining_category_balances_cents"] == 17500
    assert third_summary["reconciliation_actual_cents"] == 54000
    assert get_period_unallocated_balance(third) == 36500
    assert get_period_income(first) == 50000
    assert get_total_new_category_allocations(first) == 10000
    assert get_unbudgeted_expenses(first) == 1000
    assert get_total_remaining_category_balances(third) == 17500
    assert get_funding_shortfall(third) == 0
    assert get_opening_unallocated_balance() == 0
    assert get_next_period_planned_allocation(third)["allocation_cents"] == 10000
    assert get_current_period(date(2026, 2, 11))["start_date"] == third["start_date"]
    assert get_funding_history(date(2026, 2, 11))[-1]["period"]["start_date"] == third["start_date"]
    assert get_budget_history(today=date(2026, 2, 11))[-1]["period"]["start_date"] == third["start_date"]


def test_opening_balance_shortfall_and_historical_corrections(db):
    groceries = add_category("Groceries")
    unbudgeted = add_category("Unbudgeted")
    set_category_budget(unbudgeted, 0, active=False)
    first, second = ensure_periods_initialized(date(2026, 1, 20))
    update_budget_settings(opening_unallocated_cents=5000)
    add_transaction(2000, "Pay", groceries, date(2026, 1, 3), "income")
    purchase_id = add_transaction(10000, "Groceries", groceries, date(2026, 1, 4))
    add_transaction(3000, "Other", unbudgeted, date(2026, 1, 5))

    first_summary = get_period_funding_summary(first)
    assert first_summary["previous_unallocated_cents"] == 5000
    assert first_summary["unallocated_cents"] == -6000
    assert first_summary["funding_shortfall_cents"] == 6000
    assert first_summary["reconciliation_difference_cents"] == 0
    assert get_funding_shortfall(first) == 6000

    # A historical override reduces both the envelope deduction and category funds.
    set_period_allocation(first["start_date"], groceries, 8000)
    assert get_period_funding_summary(first)["reconciliation_difference_cents"] == 0
    assert get_period_funding_summary(first)["unallocated_cents"] == -4000

    # Editing/reassigning/deleting transactions changes historical funding dynamically.
    assert update_transaction(purchase_id, amount_cents=5000)
    assert get_period_funding_summary(first)["reconciliation_difference_cents"] == 0
    assert update_transaction(purchase_id, category_id=unbudgeted)
    moved = get_period_funding_summary(first)
    assert moved["unbudgeted_expenses_cents"] == 8000
    assert moved["reconciliation_difference_cents"] == 0
    assert delete_transaction(purchase_id)
    assert get_period_funding_summary(first)["reconciliation_difference_cents"] == 0
    assert get_period_funding_summary(second)["reconciliation_difference_cents"] == 0


def test_unbudgeted_status_uses_period_snapshot_not_current_configuration(db):
    category_id = add_category("Special")
    set_category_budget(category_id, 4000, active=False)
    first = ensure_periods_initialized(date(2026, 1, 10))[0]
    set_category_budget(category_id, 7000, active=True)
    add_transaction(2500, "Before budget", category_id, date(2026, 1, 4))
    assert get_period_allocation(first, category_id) is None
    assert get_unbudgeted_expenses(first) == 2500
    assert get_period_funding_summary(first)["reconciliation_difference_cents"] == 0


def test_disabled_category_keeps_envelope_and_reconciles(db):
    from app.services.budgets import get_period_summary
    hobbies = add_category("Hobbies")
    first = ensure_periods_initialized(date(2026, 1, 3))[0]
    add_transaction(2500, "First hobby", hobbies, date(2026, 1, 3))
    assert get_category_remaining(hobbies, first) == 7500
    set_category_budget(hobbies, 10_000, active=False)
    second = ensure_periods_initialized(date(2026, 1, 17))[-1]
    add_transaction(1500, "Second hobby", hobbies, date(2026, 1, 17))
    assert get_category_remaining(hobbies, second) == 6000
    assert get_period_summary(second)["categories"][0]["remaining_cents"] == 6000
    set_category_budget(hobbies, 10_000, active=True)
    third = ensure_periods_initialized(date(2026, 1, 31))[-1]
    assert get_category_remaining(hobbies, third) == 16_000
    assert get_period_funding_summary(third)["reconciliation_difference_cents"] == 0
    assert sum(row["remaining_cents"] for row in get_period_summary(third)["categories"]) == get_total_remaining_category_balances(third)


def test_inactive_setup_preview_and_activation_are_explicit_and_idempotent(db, monkeypatch):
    from app.services.budgets import (activate_budgeting, get_budget_status,
        get_setup_preview, update_budget_settings)
    from app.models import BudgetPeriod, BudgetAllocation
    groceries = add_category("Groceries")
    hobbies = add_category("Hobbies")
    # Turn off the fixture's explicit test seeding before configuring the scenario.
    update_budget_settings(opening_unallocated_cents=50_000)
    set_category_budget(groceries, 10_000)
    set_category_budget(hobbies, 10_000)
    add_transaction(20_000, "Pay before setup", groceries, date(2026, 1, 1), "income")
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 2))
    with db.begin() as session:
        session.query(BudgetAllocation).delete()
        session.query(BudgetPeriod).delete()
        settings = session.get(BudgetSettings, 1)
        settings.budget_status = "inactive"
        settings.anchor_date = date(2026, 1, 2)
        settings.tracking_start_date = date(2026, 1, 2)
    assert ensure_periods_initialized(date(2026, 1, 2)) == []
    with pytest.raises(ValueError, match="after budgeting is active"):
        set_period_allocation(date(2026, 1, 2), groceries, 1000)
    assert get_setup_preview()["history_included"] is False
    assert get_setup_preview()["starting_funding_cents"] == 50_000
    activate_budgeting()
    activate_budgeting()
    assert get_budget_status()["status"] == "active"
    period = ensure_periods_initialized(date(2026, 1, 2))[0]
    assert get_period_unallocated_balance(period) == 30_000
    assert get_category_remaining(groceries, period) == 10_000
    assert get_category_remaining(hobbies, period) == 10_000
    with db() as session:
        assert len(session.query(BudgetPeriod).all()) == 1
        assert len(session.query(BudgetAllocation).all()) == 2


def test_three_period_funding_and_disabled_category_acceptance(db, monkeypatch):
    from app.services.budgets import activate_budgeting, get_period_summary
    groceries = add_category("Groceries")
    hobbies = add_category("Hobbies")
    set_category_budget(groceries, 10_000)
    set_category_budget(hobbies, 10_000)
    update_budget_settings(opening_unallocated_cents=50_000)
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 2))
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    assert ensure_periods_initialized(date(2026, 1, 2)) == []
    activate_budgeting()
    first = ensure_periods_initialized(date(2026, 1, 2))[0]
    assert get_period_unallocated_balance(first) == 30_000
    assert (get_category_remaining(groceries, first), get_category_remaining(hobbies, first)) == (10_000, 10_000)
    add_transaction(2500, "Hobby purchase", hobbies, date(2026, 1, 3))
    add_transaction(20_000, "Paycheck", groceries, date(2026, 1, 4), "income")
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 16))
    second = ensure_periods_initialized(date(2026, 1, 16))[-1]
    assert (get_category_remaining(groceries, second), get_category_remaining(hobbies, second)) == (20_000, 17_500)
    assert get_period_unallocated_balance(second) == 30_000
    assert get_total_remaining_category_balances(second) == 37_500
    assert get_period_funding_summary(second)["reconciliation_difference_cents"] == 0
    set_category_budget(hobbies, 10_000, active=False)
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 30))
    third = ensure_periods_initialized(date(2026, 1, 30))[-1]
    assert (get_category_remaining(groceries, third), get_category_remaining(hobbies, third)) == (30_000, 17_500)
    assert get_period_unallocated_balance(third) == 20_000
    assert get_total_remaining_category_balances(third) == 47_500
    summary = get_period_funding_summary(third)
    assert summary["reconciliation_difference_cents"] == 0
    assert summary["unallocated_cents"] + summary["total_remaining_category_balances_cents"] == 67_500
    assert ensure_periods_initialized(date(2026, 1, 30)) == [first, second, third]


def test_scheduled_budget_does_not_allocate_before_selected_date(db, monkeypatch):
    from app.services.budgets import get_budget_status, schedule_budget_activation
    category_id = add_category("Groceries")
    set_category_budget(category_id, 10_000)
    update_budget_settings(opening_unallocated_cents=25_000)
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 2))
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    schedule_budget_activation(date(2026, 1, 16))
    assert get_budget_status()["status"] == "scheduled"
    assert ensure_periods_initialized(date(2026, 1, 15)) == []
    with db() as session:
        assert session.query(BudgetPeriod).count() == 0
    monkeypatch.setattr("app.services.budgets._local_today", lambda settings: date(2026, 1, 16))
    period = ensure_periods_initialized(date(2026, 1, 16))
    assert len(period) == 1 and period[0]["start_date"] == date(2026, 1, 16)
