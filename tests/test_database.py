from datetime import date

from app.services.categories import add_category, get_category
from app.services.transactions import add_transaction, get_transaction


def test_database_service_round_trip(db):
    category_id = add_category("Dining out")
    transaction_id = add_transaction(1550, "Lunch", category_id, date(2026, 2, 11),
                                     original_message="15.50 lunch")
    category = get_category(category_id)
    transaction = get_transaction(transaction_id)
    assert category["name"] == "Dining out"
    assert transaction["category_id"] == category_id
    assert transaction["amount_cents"] == 1550
    assert transaction["original_message"] == "15.50 lunch"


def test_test_database_enables_foreign_keys_and_busy_timeout(db):
    with db.kw["bind"].connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 5000
