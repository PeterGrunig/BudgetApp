from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.bot import handlers
from app.schemas import ParsedMessage, ParsedTransaction

TEST_TODAY = date(2026, 2, 11)


@pytest.fixture(autouse=True)
def freeze_handler_date(monkeypatch):
    monkeypatch.setattr(handlers, "_today", lambda: TEST_TODAY)


def make_context(args=(), user_id=42):
    return SimpleNamespace(args=list(args), application=SimpleNamespace(bot_data={"authorized_user_id": user_id}))


def make_update(user_id=42, chat_type="private"):
    message = SimpleNamespace(reply_text=AsyncMock())
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id),
                           effective_chat=SimpleNamespace(type=chat_type), effective_message=message)


@pytest.mark.asyncio
async def test_start_and_help():
    update = make_update()
    context = make_context()
    await handlers.start(update, context)
    assert update.effective_message.reply_text.await_args.args == ("Budget bot is online!",)
    await handlers.help_command(update, context)
    assert "/add" in update.effective_message.reply_text.await_args.args[0]
    assert "/budget" in update.effective_message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_rejects_unauthorized_or_group_messages():
    for update in (make_update(999), make_update(chat_type="group")):
        await handlers.start(update, make_context())
        update.effective_message.reply_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_categories_and_add(db, monkeypatch):
    from app.services.categories import add_category
    category_id = add_category("Food")
    update = make_update()
    await handlers.categories_command(update, make_context())
    assert f"{category_id}: Food" in update.effective_message.reply_text.await_args.args[0]
    monkeypatch.setattr(handlers, "add_transaction", lambda cents, desc, category, tx_date: 7)
    await handlers.add_command(update, make_context(("12.34", str(category_id), "Coffee", "shop")))
    assert "ID 7" in update.effective_message.reply_text.await_args.args[0]
    assert update.effective_message.reply_text.await_args.kwargs["reply_markup"] is None
    assert handlers._amount_to_cents("0.01") == 1
    assert handlers._amount_to_cents("12.34") == 1234
    with pytest.raises(ValueError):
        handlers._amount_to_cents("1.001")


@pytest.mark.asyncio
async def test_add_validation_and_invalid_category(db, monkeypatch):
    update = make_update()
    await handlers.add_command(update, make_context(("2.00", "1")))
    assert "Usage" in update.effective_message.reply_text.await_args.args[0]
    monkeypatch.setattr(handlers, "add_transaction", lambda *args: (_ for _ in ()).throw(ValueError()))
    await handlers.add_command(update, make_context(("2.00", "1", "Coffee")))
    assert "category does not exist" in update.effective_message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_recent_and_delete(db, monkeypatch):
    monkeypatch.setattr(handlers, "get_transactions", lambda: [
        {"id": i, "date": date(2026, 1, i).isoformat(), "amount_cents": 100,
         "description": f"item {i}"} for i in range(1, 13)])
    update = make_update()
    await handlers.recent_command(update, make_context())
    response = update.effective_message.reply_text.await_args.args[0]
    assert "#12" in response and "#3" in response and "#2" not in response
    monkeypatch.setattr(handlers, "delete_transaction", lambda transaction_id: transaction_id == 12)
    await handlers.delete_command(update, make_context(("12",)))
    assert "Deleted transaction 12" in update.effective_message.reply_text.await_args.args[0]
    await handlers.delete_command(update, make_context(("999",)))
    assert "not found" in update.effective_message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_natural_language_multiple_and_duplicate(db, monkeypatch):
    from app.services.categories import add_category
    from app.services.transactions import get_transactions
    uncategorized = add_category("Uncategorized")
    parsed = ParsedMessage(transactions=[
        ParsedTransaction(amount_cents=100, description="Tea", category_id=uncategorized,
                          transaction_date=TEST_TODAY, transaction_type="expense"),
        ParsedTransaction(amount_cents=200, description="Refund", category_id=999,
                          transaction_date=TEST_TODAY, transaction_type="income"),
    ])
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed))
    update = make_update()
    update.effective_message.text = "Tea and refund"
    update.effective_message.chat_id = 12
    update.effective_message.message_id = 34
    await handlers.handle_message(update, make_context())
    await handlers.handle_message(update, make_context())
    rows = get_transactions()
    assert len(rows) == 2
    assert {row["category_id"] for row in rows} == {uncategorized}
    assert update.effective_message.reply_text.await_count == 1
    confirmation = update.effective_message.reply_text.await_args.args[0]
    assert "Expense: $1.00 — Tea (Uncategorized)" in confirmation
    assert "Income: $2.00 — Refund (Uncategorized)" in confirmation


@pytest.mark.asyncio
async def test_missing_amount_clarifies_and_api_failure_is_safe(db, monkeypatch):
    from app.services.categories import add_category
    add_category("Uncategorized")
    update = make_update()
    update.effective_message.text = "I bought lunch"
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=ParsedMessage(clarification="How much was it?")))
    await handlers.handle_message(update, make_context())
    assert update.effective_message.reply_text.await_args.args == ("How much was it?",)
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(side_effect=RuntimeError("api key should not leak")))
    await handlers.handle_message(update, make_context())
    assert "try again" in update.effective_message.reply_text.await_args.args[0]


def configure_budget_from_today():
    from app.services.budgets import update_budget_settings
    today = TEST_TODAY
    update_budget_settings(anchor_date=today, tracking_start_date=today)
    return today


def message_with_text(text="I bought something"):
    update = make_update()
    update.effective_message.text = text
    update.effective_message.chat_id = 12
    update.effective_message.message_id = 100
    return update


def parsed_expenses(*items):
    return ParsedMessage(transactions=[
        ParsedTransaction(amount_cents=amount, description=description, category_id=category_id,
                          transaction_date=transaction_date, transaction_type=transaction_type)
        for amount, description, category_id, transaction_date, transaction_type in items
    ])


@pytest.mark.asyncio
async def test_expense_confirmation_includes_remaining_and_rollover(db, monkeypatch):
    from app.services.budgets import ensure_periods_initialized
    from app.services.categories import add_category
    from app.services.transactions import add_transaction

    today = TEST_TODAY
    uncategorized_id = add_category("Uncategorized")
    hobby_id = add_category("Hobbies")
    # Give this category a prior pay period with $75 to roll forward.
    from app.services.budgets import update_budget_settings
    update_budget_settings(anchor_date=today - timedelta(days=14),
                           tracking_start_date=today - timedelta(days=14))
    ensure_periods_initialized(today)
    add_transaction(2500, "Earlier purchase", hobby_id, today - timedelta(days=13))
    update = message_with_text("Hobby purchase")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (2500, "New purchase", hobby_id, today, "expense"))))

    await handlers.handle_message(update, make_context())

    confirmation = update.effective_message.reply_text.await_args.args[0]
    assert "Recorded:" in confirmation and "$150.00 remaining in Hobbies, including rollover." in confirmation
    assert "#" in confirmation and "New purchase" in confirmation and "Hobbies" in confirmation
    keyboard = update.effective_message.reply_text.await_args.kwargs["reply_markup"]
    assert keyboard.inline_keyboard[0][0].callback_data.startswith("undo:")


@pytest.mark.asyncio
async def test_negative_balance_and_multiple_expenses_same_category(db, monkeypatch):
    from app.services.categories import add_category
    from app.services.transactions import add_transaction, get_transactions

    today = configure_budget_from_today()
    add_category("Uncategorized")
    dining_id = add_category("Dining out")
    add_transaction(11000, "Earlier meal", dining_id, today)
    update = message_with_text("Two expenses")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (500, "Coffee", dining_id, today, "expense"),
        (500, "Snack", dining_id, today, "expense"))))

    await handlers.handle_message(update, make_context())

    confirmation = update.effective_message.reply_text.await_args.args[0]
    assert "$20.00 over budget in Dining out." in confirmation
    assert confirmation.count("over budget in Dining out") == 1
    assert "Coffee" in confirmation and "Snack" in confirmation
    assert len(get_transactions()) == 3


@pytest.mark.asyncio
async def test_income_no_budget_and_backdated_expense(db, monkeypatch):
    from datetime import timedelta
    from app.services.budgets import set_category_budget, update_budget_settings
    from app.services.categories import add_category

    today = TEST_TODAY
    uncategorized_id = add_category("Uncategorized")
    income_id = add_category("Income")
    food_id = add_category("Food")
    inactive_id = add_category("Inactive")
    update_budget_settings(anchor_date=today - timedelta(days=14),
                           tracking_start_date=today - timedelta(days=14))
    set_category_budget(inactive_id, 10000, active=False)

    income_update = message_with_text("Paycheck")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (50000, "Paycheck", income_id, today, "income"))))
    await handlers.handle_message(income_update, make_context())
    assert "Income: $500.00" in income_update.effective_message.reply_text.await_args.args[0]
    assert "remaining" not in income_update.effective_message.reply_text.await_args.args[0]

    # The transaction belongs to the previous period and should name its dates.
    backdated_update = message_with_text("Earlier lunch")
    backdated_update.effective_message.message_id = 101
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (1000, "Earlier lunch", food_id, today - timedelta(days=1), "expense"))))
    await handlers.handle_message(backdated_update, make_context())
    assert "Previous pay period" in backdated_update.effective_message.reply_text.await_args.args[0]

    inactive_update = message_with_text("Inactive purchase")
    inactive_update.effective_message.message_id = 102
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (1000, "Inactive purchase", inactive_id, today, "expense"))))
    await handlers.handle_message(inactive_update, make_context())
    assert "Recorded:" in inactive_update.effective_message.reply_text.await_args.args[0]
    assert "remaining" not in inactive_update.effective_message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_budget_failure_confirms_saved_transaction_without_duplicate(db, monkeypatch):
    from app.services.categories import add_category
    from app.services.transactions import get_transactions

    category_id = add_category("Food")
    add_category("Uncategorized")
    update = message_with_text("Lunch")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (1500, "Lunch", category_id, TEST_TODAY, "expense"))))
    monkeypatch.setattr(handlers, "get_category_budgets", lambda: (_ for _ in ()).throw(RuntimeError("private detail")))

    await handlers.handle_message(update, make_context())
    await handlers.handle_message(update, make_context())

    confirmation = update.effective_message.reply_text.await_args.args[0]
    assert "Recorded:" in confirmation
    assert "temporarily unavailable" in confirmation
    assert len(get_transactions()) == 1


@pytest.mark.asyncio
async def test_database_write_failure_never_confirms_a_transaction(db, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from app.services.categories import add_category

    category_id = add_category("Groceries")
    add_category("Uncategorized")
    update = message_with_text("Lunch")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (2500, "Lunch", category_id, TEST_TODAY, "expense"))))
    monkeypatch.setattr(handlers, "add_transactions_once", lambda *args: (_ for _ in ()).throw(
        OperationalError("INSERT", {}, RuntimeError("database locked"))))
    await handlers.handle_message(update, make_context())
    response = update.effective_message.reply_text.await_args.args[0]
    assert "process that message" in response
    assert "Recorded:" not in response


@pytest.mark.asyncio
async def test_budget_command_and_case_insensitive_category(db):
    from app.services.categories import add_category

    configure_budget_from_today()
    add_category("Uncategorized")
    add_category("Hobbies")
    update = make_update()
    await handlers.budget_command(update, make_context())
    response = update.effective_message.reply_text.await_args.args[0]
    assert "Pay period:" in response and "until the next pay period" in response
    assert "Hobbies" in response and "Total remaining:" in response

    await handlers.budget_command(update, make_context(("hObBiEs",)))
    detail = update.effective_message.reply_text.await_args.args[0]
    assert "Hobbies budget" in detail
    assert "Base allocation:" in detail and "Rollover:" in detail
    assert "Total available:" in detail and "Amount spent:" in detail


@pytest.mark.asyncio
async def test_future_tracking_start_is_reported_as_not_started(db, monkeypatch):
    from app.services.budgets import update_budget_settings
    from app.services.categories import add_category

    tracking_start = TEST_TODAY + timedelta(days=1)
    update_budget_settings(anchor_date=tracking_start, tracking_start_date=tracking_start)
    category_id = add_category("Food")
    add_category("Uncategorized")
    update = message_with_text("Lunch")
    monkeypatch.setattr(handlers, "parse_message", AsyncMock(return_value=parsed_expenses(
        (1200, "Lunch", category_id, TEST_TODAY, "expense"))))

    await handlers.handle_message(update, make_context())
    confirmation = update.effective_message.reply_text.await_args.args[0]
    assert "Recorded:" in confirmation
    assert "Budget tracking starts" in confirmation
    assert "temporarily unavailable" not in confirmation

    await handlers.budget_command(update, make_context())
    assert "Budget tracking starts" in update.effective_message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_budget_and_undo_authorization_and_undo_action(db):
    from app.services.categories import add_category
    from app.services.transactions import add_transaction, get_transaction

    category_id = add_category("Food")
    transaction_id = add_transaction(1200, "Lunch", category_id, TEST_TODAY)
    unauthorized = make_update(user_id=99)
    await handlers.budget_command(unauthorized, make_context(user_id=42))
    unauthorized.callback_query = SimpleNamespace(
        data=f"undo:{transaction_id}", answer=AsyncMock(), edit_message_reply_markup=AsyncMock(),
        message=SimpleNamespace(reply_markup=None),
    )
    await handlers.undo_callback(unauthorized, make_context(user_id=42))
    unauthorized.callback_query.answer.assert_not_awaited()
    assert get_transaction(transaction_id) is not None

    authorized = make_update()
    token = get_transaction(transaction_id)["undo_token"]
    authorized.callback_query = SimpleNamespace(
        data=f"undo:{token}", answer=AsyncMock(), edit_message_reply_markup=AsyncMock(),
        message=SimpleNamespace(reply_markup=None),
    )
    await handlers.undo_callback(authorized, make_context())
    authorized.callback_query.answer.assert_awaited_once_with("Transaction removed.")
    assert get_transaction(transaction_id) is None
