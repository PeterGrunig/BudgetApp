from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.bot import handlers
from app.schemas import ParsedMessage, ParsedTransaction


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
                          transaction_date=date.today(), transaction_type="expense"),
        ParsedTransaction(amount_cents=200, description="Refund", category_id=999,
                          transaction_date=date.today(), transaction_type="income"),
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
