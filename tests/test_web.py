import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.services.categories import add_category
from app.services.transactions import add_transaction, get_transactions
from app.web.server import create_app


def csrf_token(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def test_overview_and_empty_state(db):
    client = TestClient(create_app(initialize=False))
    response = client.get("/?year=2026&month=3")
    assert response.status_code == 200
    assert "No expenses in this month yet" in response.text
    assert "$0.00" in response.text
    assert "/static/dashboard.css?v=20261229-4" in response.text
    stylesheet = client.get("/static/dashboard.css?v=20261229-4")
    assert stylesheet.status_code == 200
    assert ".sidebar" in stylesheet.text and "--green: #356448" in stylesheet.text
    assert client.get("/static/theme.js").status_code == 200


def test_transaction_filters_and_crud_with_csrf(db):
    category_id = add_category("Groceries", "At home", "#44aa77")
    client = TestClient(create_app(initialize=False))
    page = client.get("/transactions?year=2026&month=12")
    token = csrf_token(page.text)
    assert page.status_code == 200
    assert client.post("/transactions", data={"description": "Bread", "amount": "4.25",
        "category_id": category_id, "transaction_date": "2026-12-20", "transaction_type": "expense"},
        follow_redirects=False).status_code == 403
    created = client.post("/transactions", data={"csrf_token": token, "description": "Bread",
        "amount": "4.25", "category_id": category_id, "transaction_date": "2026-12-20",
        "transaction_type": "expense"}, follow_redirects=False)
    assert created.status_code == 303
    assert "Bread" in client.get("/transactions?year=2026&month=12&search=Bread").text
    partial = client.get("/transactions?year=2026&month=12&search=Bread",
                         headers={"HX-Request": "true"})
    assert "<html" not in partial.text and "Bread" in partial.text
    row = get_transactions()[0]
    edited = client.post(f"/transactions/{row['id']}/edit", data={"csrf_token": token,
        "description": "Bread and milk", "amount": "5.50", "category_id": category_id,
        "transaction_date": "2026-12-21", "transaction_type": "expense"}, follow_redirects=False)
    assert edited.status_code == 303
    assert get_transactions()[0]["amount_cents"] == 550
    deleted = client.post(f"/transactions/{row['id']}/delete", data={"csrf_token": token}, follow_redirects=False)
    assert deleted.status_code == 303
    assert get_transactions() == []


def test_categories_page_management_and_settings_separation(db):
    client = TestClient(create_app(initialize=False))
    page = client.get("/categories")
    token = csrf_token(page.text)
    assert page.status_code == 200 and 'href="/categories"' in page.text
    assert "Your categories" in page.text and "Remembered category preferences" in page.text
    category_response = client.post("/categories", data={"csrf_token": token,
        "name": "Hobbies", "description": "Personal projects", "color": "#123abc"}, follow_redirects=False)
    assert category_response.status_code == 303
    from app.services.categories import get_categories
    category = get_categories()[0]
    assert category["description"] == "Personal projects"
    from app.services.budgets import set_category_budget
    set_category_budget(category["id"], 3456)
    category_page = client.get("/categories")
    assert "Personal projects" in category_page.text
    assert "$34.56 / 14 days" in category_page.text
    changed = client.post(f"/categories/{category['id']}", data={"csrf_token": token,
        "name": "Projects", "description": "Customized project purchases", "color": "#2255aa"},
        follow_redirects=False)
    assert changed.status_code == 303
    assert get_categories()[0]["description"] == "Customized project purchases"
    preference_response = client.post("/categories/preferences", data={"csrf_token": token,
        "description": "LEGO", "category_id": category["id"]}, follow_redirects=False)
    assert preference_response.status_code == 303
    from app.services.category_preferences import get_category_preferences
    preference = get_category_preferences()[0]
    assert "lego" in client.get("/categories").text
    updated = client.post(f"/categories/preferences/{preference['id']}",
        data={"csrf_token": token, "category_id": category["id"]}, follow_redirects=False)
    assert updated.status_code == 303
    deleted = client.post(f"/categories/preferences/{preference['id']}/delete",
        data={"csrf_token": token}, follow_redirects=False)
    assert deleted.status_code == 303
    deleted_category = client.post(f"/categories/{category['id']}/delete",
        data={"csrf_token": token}, follow_redirects=False)
    assert deleted_category.status_code == 303
    assert all(item["id"] != category["id"] for item in get_categories())
    settings = client.get("/settings")
    assert "System status" in settings.text
    assert "Data Management" in settings.text
    assert "Remembered category preferences" not in settings.text
    assert "Create category" not in settings.text


def test_categories_archiving_system_protection_and_restore(db):
    from app.services.categories import delete_category, get_archived_categories, get_categories
    from app.services.transactions import add_transaction
    client = TestClient(create_app(initialize=False))
    category_id = add_category("Hobbies", "Creative projects", "#338844")
    add_category("Income")
    add_category("Uncategorized")
    add_transaction(1200, "LEGO", category_id, date(2026, 1, 5))
    page = client.get("/categories")
    token = csrf_token(page.text)
    removed = client.post(f"/categories/{category_id}/delete", data={"csrf_token": token},
                          follow_redirects=False)
    assert removed.status_code == 303
    assert any(item["id"] == category_id for item in get_archived_categories())
    archived_page = client.get("/categories")
    assert "Archived categories" in archived_page.text and "Creative projects" in archived_page.text
    restored = client.post(f"/categories/{category_id}/restore", data={"csrf_token": token},
                           follow_redirects=False)
    assert restored.status_code == 303
    assert any(item["id"] == category_id for item in get_categories())
    system = next(item for item in get_categories() if item["name"] == "Income")
    with pytest.raises(ValueError, match="System categories"):
        delete_category(system["id"])


def test_https_origin_validation_works_behind_local_tailscale_proxy(db):
    hostname = "budget-pi.example.ts.net"
    client = TestClient(create_app(initialize=False), base_url=f"https://{hostname}",
                        client=("127.0.0.1", 51800))
    page = client.get("/categories", headers={"x-forwarded-proto": "https"})
    token = csrf_token(page.text)
    accepted = client.post("/categories", headers={"Origin": f"https://{hostname}"},
        data={"csrf_token": token, "name": "Private test", "description": "", "color": "#64748b"},
        follow_redirects=False)
    assert accepted.status_code == 303
    rejected = client.post("/categories", headers={"Origin": "https://attacker.invalid"},
        data={"csrf_token": token, "name": "Rejected", "description": "", "color": "#64748b"},
        follow_redirects=False)
    assert rejected.status_code == 403


def test_settings_system_status_and_latest_backup(db, monkeypatch):
    from app.services import data_management, health
    monkeypatch.setattr(data_management, "engine", db.kw["bind"])
    monkeypatch.setattr(health, "database_ready", lambda: True)
    monkeypatch.setattr(health, "get_telegram_heartbeat", lambda: {
        "status": "stale", "last_heartbeat": "2026-12-29T12:00:00+00:00"})
    backup = data_management.backup_database(bind=db.kw["bind"])
    client = TestClient(create_app(initialize=False))
    settings = client.get("/settings")
    assert settings.status_code == 200
    assert "Dashboard" in settings.text and "Running" in settings.text
    assert "Database" in settings.text and "Connected" in settings.text
    assert "Heartbeat stale" in settings.text
    assert backup.name in settings.text
    assert "Manual or scheduled backup" in settings.text
    assert "Most recent successful backup" in settings.text
    assert "Dashboard uptime" in settings.text


def test_invalid_amount_and_month_are_rejected(db):
    client = TestClient(create_app(initialize=False))
    assert client.get("/?month=14").status_code == 400
    category_id = add_category("Food")
    page = client.get("/transactions")
    response = client.post("/transactions", data={"csrf_token": csrf_token(page.text),
        "description": "Meal", "amount": "1.999", "category_id": category_id,
        "transaction_date": date(2026, 2, 11).isoformat(), "transaction_type": "expense"})
    assert response.status_code == 400


def test_budget_setup_preview_activation_and_future_period_read_only(db, monkeypatch):
    from app.models import BudgetSettings, BudgetPeriod
    from app.services import budgets, data_management
    from app.services.categories import add_category
    from app.services.transactions import add_transaction
    from app.services.budgets import (set_category_budget, get_period_unallocated_balance,
        get_current_period)
    from datetime import date
    today = date(2026, 12, 29)
    monkeypatch.setattr(budgets, "_local_today", lambda settings: today)
    monkeypatch.setattr(budgets, "get_local_today", lambda: today)
    monkeypatch.setattr(data_management, "engine", db.kw["bind"])
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    hobbies = add_category("Hobbies")
    income = add_category("Income")
    set_category_budget(hobbies, 20_000)
    add_transaction(50_000, "Paycheck today", income, today, "income")

    client = TestClient(create_app(initialize=False), client=("127.0.0.1", 51000))
    setup = client.get("/budgets")
    token = csrf_token(setup.text)
    assert setup.status_code == 200
    assert "Start Budgeting" in setup.text
    assert "$300.00" in setup.text
    assert "No historical periods" not in setup.text
    activated = client.post("/budgets/start", data={"csrf_token": token,
        "first_payday": today.isoformat(), f"allocation_{hobbies}": "200.00",
        "opening_unallocated": "0"}, follow_redirects=False)
    assert activated.status_code == 303 and "budgeting-started" in activated.headers["location"]
    dashboard = client.get("/budgets")
    assert dashboard.status_code == 200
    assert "UNALLOCATED MONEY" in dashboard.text
    assert "$300.00" in dashboard.text
    period = get_current_period(today)
    assert get_period_unallocated_balance(period) == 30_000
    changed_default = client.post("/budgets/defaults", data={"csrf_token": token,
        f"allocation_{hobbies}": "250.00"},
        follow_redirects=False)
    assert changed_default.status_code == 303
    override = client.post("/budgets/period-allocation", data={"csrf_token": token,
        "period_start": today.isoformat(), "category_id": str(hobbies), "allocation": "250.00"},
        follow_redirects=False)
    assert override.status_code == 303
    from app.services.budgets import get_period_funding_summary, get_category_remaining
    assert get_period_funding_summary(period)["reconciliation_difference_cents"] == 0
    assert get_period_funding_summary(period)["unallocated_cents"] == 25_000
    assert get_category_remaining(hobbies, period) == 25_000
    with db() as session:
        count = session.query(BudgetPeriod).count()
    preview = client.get("/budgets?period=next")
    assert preview.status_code == 200 and "READ-ONLY PREVIEW" in preview.text
    with db() as session:
        assert session.query(BudgetPeriod).count() == count


def test_data_management_confirmation_csrf_backup_and_reset(db, monkeypatch):
    from app.models import BudgetSettings
    from app.services import data_management
    from app.services.categories import add_category
    from app.services.budgets import set_category_budget, ensure_periods_initialized
    from datetime import date
    monkeypatch.setattr(data_management, "engine", db.kw["bind"])
    category_id = add_category("Food")
    set_category_budget(category_id, 10_000)
    ensure_periods_initialized(date(2026, 1, 3))
    client = TestClient(create_app(initialize=False), client=("127.0.0.1", 51001))
    page = client.get("/settings")
    token = csrf_token(page.text)
    assert "Data Management" in page.text
    assert client.post("/settings/data/reset-budgets", data={"csrf_token": token},
                       follow_redirects=False).status_code == 400
    no_csrf = client.post("/settings/data/reset-budgets", data={"confirmation": "yes"},
                          follow_redirects=False)
    assert no_csrf.status_code == 403
    reset = client.post("/settings/data/reset-budgets", data={"csrf_token": token,
        "confirmation": "yes"}, follow_redirects=False)
    assert reset.status_code == 303 and "reset-budgets-complete" in reset.headers["location"]
    with db() as session:
        assert session.get(BudgetSettings, 1).budget_status == "inactive"
    page = client.get("/settings")
    token = csrf_token(page.text)
    assert client.get("/settings/data/export").status_code == 405
    assert client.post("/settings/data/export").status_code == 403
    assert client.post("/settings/data/export", data={"csrf_token": token}).status_code == 200
    page = client.get("/settings")
    token = csrf_token(page.text)
    assert client.post("/settings/data/factory-reset", data={"csrf_token": token,
        "confirmation": "no"}, follow_redirects=False).status_code == 400
    reset = client.post("/settings/data/factory-reset", data={"csrf_token": token,
        "confirmation": "RESET"}, follow_redirects=False)
    assert reset.status_code == 303 and "/budgets" in reset.headers["location"]


def test_data_management_backup_failure_preserves_database(db, monkeypatch):
    from app.models import BudgetSettings
    from app.services import data_management
    from app.services.categories import add_category
    monkeypatch.setattr(data_management, "engine", db.kw["bind"])
    category_id = add_category("Keep me")
    def fail_backup(*args, **kwargs):
        raise OSError("backup unavailable")
    monkeypatch.setattr(data_management, "reset_budget_history_and_configuration", fail_backup)
    client = TestClient(create_app(initialize=False), client=("127.0.0.1", 51002))
    page = client.get("/settings")
    response = client.post("/settings/data/reset-budgets", data={
        "csrf_token": csrf_token(page.text), "confirmation": "yes"}, follow_redirects=False)
    assert response.status_code == 303 and "reset-budgets-failed" in response.headers["location"]
    from app.services.categories import get_category
    assert get_category(category_id)["name"] == "Keep me"
    with db() as session:
        assert session.get(BudgetSettings, 1).budget_status == "active"


def test_custom_payday_schedule_is_saved_without_creating_periods(db, monkeypatch):
    from app.models import BudgetPeriod, BudgetSettings
    from app.services import budgets
    from datetime import date
    today = date(2026, 12, 29)
    monkeypatch.setattr(budgets, "_local_today", lambda settings: today)
    monkeypatch.setattr(budgets, "get_local_today", lambda: today)
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    client = TestClient(create_app(initialize=False), client=("127.0.0.1", 51003))
    page = client.get("/budgets")
    scheduled_date = date(2027, 1, 10)
    response = client.post("/budgets/start", data={"csrf_token": csrf_token(page.text),
        "first_payday": scheduled_date.isoformat(), "opening_unallocated": "0"}, follow_redirects=False)
    assert response.status_code == 303
    scheduled_page = client.get("/budgets")
    assert "Budgeting starts 2027-01-10" in scheduled_page.text
    with db() as session:
        assert session.get(BudgetSettings, 1).budget_status == "scheduled"
        assert session.query(BudgetPeriod).count() == 0


def test_setup_start_saves_entered_allotments_and_funds_immediately(db, monkeypatch):
    from app.models import BudgetPeriod, BudgetSettings
    from app.services import budgets
    from app.services.budgets import (get_category_remaining, get_current_period,
        get_period_funding_summary, get_period_unallocated_balance,
        get_next_period_planned_allocation, get_budget_status)
    from datetime import timedelta
    today = date(2026, 1, 2)
    monkeypatch.setattr(budgets, "_local_today", lambda settings: today)
    monkeypatch.setattr(budgets, "get_local_today", lambda: today)
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    groceries = add_category("Groceries")
    hobbies = add_category("Hobbies")
    uncategorized = add_category("Uncategorized")
    income_category = add_category("Income")
    add_transaction(80_000, "Paycheck", income_category, today, "income")
    client = TestClient(create_app(initialize=False))
    setup = client.get("/budgets")
    assert setup.status_code == 200
    assert "Save setup" not in setup.text
    assert "active_category_ids" not in setup.text
    assert 'action="/budgets/confirm"' in setup.text
    assert "Start Budgeting" in setup.text and "first_payday" in setup.text
    confirmation = client.post("/budgets/confirm", data={"csrf_token": csrf_token(setup.text),
        "first_payday": today.isoformat(), "opening_unallocated": "0",
        f"allocation_{groceries}": "100.00", f"allocation_{hobbies}": "100.00",
        f"allocation_{uncategorized}": "100.00"})
    assert confirmation.status_code == 200
    assert "Total biweekly allotment</dt><dd>$300.00" in confirmation.text
    assert "Projected unallocated after first payday</dt><dd>$500.00" in confirmation.text
    assert f'name="allocation_{groceries}" value="100.00"' in confirmation.text
    assert f'name="allocation_{hobbies}" value="100.00"' in confirmation.text
    assert f'name="allocation_{uncategorized}" value="100.00"' in confirmation.text
    assert re.search(r'class="setup-allotment"[^>]*name="allocation_' + str(groceries) + r'"[^>]*value="100\.00"', confirmation.text)
    assert "Cancel and keep editing" in confirmation.text
    with db() as session:
        assert session.query(BudgetPeriod).count() == 0
    confirmation_form = re.search(
        r'<dialog[^>]*>.*?<form method="post" action="/budgets/start">(.*?)</form>',
        confirmation.text, re.DOTALL).group(1)
    submitted_payload = dict(re.findall(
        r'<input type="hidden" name="([^"]+)" value="([^"]*)">', confirmation_form))
    assert submitted_payload[f"allocation_{groceries}"] == "100.00"
    assert submitted_payload[f"allocation_{hobbies}"] == "100.00"
    assert submitted_payload[f"allocation_{uncategorized}"] == "100.00"
    response = client.post("/budgets/start", data=submitted_payload, follow_redirects=False)
    assert response.status_code == 303 and "budgeting-started" in response.headers["location"]
    period = get_current_period(today)
    dashboard = client.get("/budgets")
    assert "$500.00" in dashboard.text
    assert get_category_remaining(groceries, period) == 10_000
    assert get_category_remaining(hobbies, period) == 10_000
    assert get_category_remaining(uncategorized, period) == 10_000
    assert get_period_unallocated_balance(period) == 50_000
    assert get_period_funding_summary(period)["reconciliation_difference_cents"] == 0
    assert get_period_funding_summary(period)["new_category_allocations_cents"] == 30_000
    assert get_period_funding_summary(period)["reconciliation_actual_cents"] == 80_000
    assert get_next_period_planned_allocation(period)["allocation_cents"] == 30_000
    assert get_budget_status()["next_payday"] == today + timedelta(days=14)
    assert dashboard.text.count("Groceries") >= 1 and dashboard.text.count("Hobbies") >= 1
    with db() as session:
        assert session.query(BudgetPeriod).count() == 1
    assert client.post("/budgets/start", data={"csrf_token": csrf_token(dashboard.text),
        "first_payday": today.isoformat(), "opening_unallocated": "0",
        f"allocation_{groceries}": "100.00", f"allocation_{hobbies}": "100.00",
        f"allocation_{uncategorized}": "100.00"}, follow_redirects=False).status_code == 409
    with db() as session:
        assert session.query(BudgetPeriod).count() == 1


def test_setup_form_validates_all_values_before_saving(db, monkeypatch):
    from app.models import BudgetSettings
    from app.services import budgets
    from app.services.budgets import get_category_budgets
    today = date(2026, 1, 2)
    monkeypatch.setattr(budgets, "_local_today", lambda settings: today)
    monkeypatch.setattr(budgets, "get_local_today", lambda: today)
    with db.begin() as session:
        session.get(BudgetSettings, 1).budget_status = "inactive"
    groceries = add_category("Groceries")
    hobbies = add_category("Hobbies")
    client = TestClient(create_app(initialize=False))
    setup = client.get("/budgets")
    existing = get_category_budgets()
    response = client.post("/budgets/start", data={"csrf_token": csrf_token(setup.text),
        "first_payday": today.isoformat(), "opening_unallocated": "500.00",
        f"allocation_{groceries}": "100.00", f"allocation_{hobbies}": "-1"})
    assert response.status_code == 400
    assert "Could not start budgeting" in response.text
    assert f'name="allocation_{groceries}" type="number" min="0" step="0.01" value="100.00"' in response.text
    assert f'name="allocation_{hobbies}" type="number" min="0" step="0.01" value="-1"' in response.text
    assert get_category_budgets() == existing
    missing = client.post("/budgets/confirm", data={"csrf_token": csrf_token(setup.text),
        "first_payday": today.isoformat(), "opening_unallocated": "500.00",
        f"allocation_{groceries}": "100.00"})
    assert missing.status_code == 400
    assert "Missing allotment for Hobbies" in missing.text
    assert f'name="allocation_{groceries}" type="number" min="0" step="0.01" value="100.00"' in missing.text
    assert get_category_budgets() == existing
