import re
from datetime import date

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
    assert "/static/dashboard.css?v=20261228-2" in response.text
    stylesheet = client.get("/static/dashboard.css?v=20261228-2")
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


def test_settings_category_and_preference_management(db):
    client = TestClient(create_app(initialize=False))
    page = client.get("/settings")
    token = csrf_token(page.text)
    category_response = client.post("/settings/categories", data={"csrf_token": token,
        "name": "Hobbies", "description": "Personal projects", "color": "#123abc"}, follow_redirects=False)
    assert category_response.status_code == 303
    from app.services.categories import get_categories
    category = get_categories()[0]
    assert category["description"] == "Personal projects"
    changed = client.post(f"/settings/categories/{category['id']}", data={"csrf_token": token,
        "name": "Projects", "description": "Customized project purchases", "color": "#2255aa"},
        follow_redirects=False)
    assert changed.status_code == 303
    assert get_categories()[0]["description"] == "Customized project purchases"
    preference_response = client.post("/settings/preferences", data={"csrf_token": token,
        "description": "LEGO", "category_id": category["id"]}, follow_redirects=False)
    assert preference_response.status_code == 303
    from app.services.category_preferences import get_category_preferences
    preference = get_category_preferences()[0]
    assert "lego" in client.get("/settings").text
    updated = client.post(f"/settings/preferences/{preference['id']}",
        data={"csrf_token": token, "category_id": category["id"]}, follow_redirects=False)
    assert updated.status_code == 303
    deleted = client.post(f"/settings/preferences/{preference['id']}/delete",
        data={"csrf_token": token}, follow_redirects=False)
    assert deleted.status_code == 303
    deleted_category = client.post(f"/settings/categories/{category['id']}/delete",
        data={"csrf_token": token}, follow_redirects=False)
    assert deleted_category.status_code == 303
    assert all(item["id"] != category["id"] for item in get_categories())


def test_invalid_amount_and_month_are_rejected(db):
    client = TestClient(create_app(initialize=False))
    assert client.get("/?month=14").status_code == 400
    category_id = add_category("Food")
    page = client.get("/transactions")
    response = client.post("/transactions", data={"csrf_token": csrf_token(page.text),
        "description": "Meal", "amount": "1.999", "category_id": category_id,
        "transaction_date": date(2026, 2, 11).isoformat(), "transaction_type": "expense"})
    assert response.status_code == 400
