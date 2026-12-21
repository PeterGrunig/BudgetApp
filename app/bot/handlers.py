from datetime import date
from decimal import Decimal, InvalidOperation

from telegram import Update
from telegram.ext import ContextTypes

from app.services.categories import get_categories
from app.services.transactions import add_transaction, delete_transaction, get_transactions


def _authorized(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    chat = update.effective_chat
    expected = context.application.bot_data.get("authorized_user_id")
    return user is not None and chat is not None and expected is not None and user.id == expected and chat.type == "private"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if _authorized(update, context):
        await update.effective_message.reply_text("Budget bot is online!")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if _authorized(update, context):
        await update.effective_message.reply_text(
            "Available commands:\n/start — status\n/help — show commands\n/categories — list categories\n"
            "/add <amount> <category_id> <description> — record an expense\n"
            "/recent — show the 10 most recent transactions\n/delete <transaction_id> — delete a transaction"
        )


async def categories_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    categories = get_categories()
    text = "Categories:\n" + "\n".join(f"{c['id']}: {c['name']}" for c in categories) if categories else "No categories found."
    await update.effective_message.reply_text(text)


def _amount_to_cents(value: str) -> int:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
        raise ValueError
    return int(amount * 100)


async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    if len(context.args) < 3:
        await update.effective_message.reply_text("Usage: /add <amount> <category_id> <description>")
        return
    try:
        cents = _amount_to_cents(context.args[0])
        category_id = int(context.args[1])
        if category_id <= 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Enter a positive amount with up to 2 decimals and a valid category ID.")
        return
    description = " ".join(context.args[2:]).strip()
    if not description:
        await update.effective_message.reply_text("Description cannot be empty.")
        return
    try:
        transaction_id = add_transaction(cents, description, category_id, date.today())
    except ValueError:
        await update.effective_message.reply_text("That category does not exist. Use /categories to see valid IDs.")
        return
    await update.effective_message.reply_text(f"Expense recorded (transaction ID {transaction_id}).")


async def recent_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    rows = sorted(get_transactions(), key=lambda row: (row["date"], row["id"]), reverse=True)[:10]
    if not rows:
        await update.effective_message.reply_text("No transactions found.")
        return
    await update.effective_message.reply_text("Recent transactions:\n" + "\n".join(
        f"#{row['id']} {row['date']} ${row['amount_cents'] / 100:.2f} — {row['description']}"
        for row in rows
    ))


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("Usage: /delete <transaction_id>")
        return
    try:
        transaction_id = int(context.args[0])
        if transaction_id <= 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Transaction ID must be a positive integer.")
        return
    if delete_transaction(transaction_id):
        await update.effective_message.reply_text(f"Deleted transaction {transaction_id}.")
    else:
        await update.effective_message.reply_text("Transaction not found.")
