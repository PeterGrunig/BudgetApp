from datetime import date
from decimal import Decimal, InvalidOperation
import logging

from telegram import Update
from telegram.ext import ContextTypes

from app.services.ai import parse_message
from app.services.categories import get_categories
from app.services.category_preferences import get_category_preferences
from app.services.transactions import add_transaction, add_transactions_once, delete_transaction, get_transactions

logger = logging.getLogger(__name__)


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


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        logger.warning("Ignored text message from unauthorized user or non-private chat")
        return
    message = update.effective_message
    if message is None or not message.text:
        logger.warning("Ignored Telegram update without text message")
        return
    stage = "category lookup"
    try:
        categories = get_categories()
        if not categories:
            raise RuntimeError("No categories configured")
        stage = "AI parsing"
        preferences = get_category_preferences()
        parsed = await parse_message(message.text, categories, date.today(), preferences)
        if parsed.clarification:
            await message.reply_text(parsed.clarification)
            return
        if not parsed.transactions:
            await message.reply_text("I couldn’t identify a completed transaction. Include an amount and what it was for.")
            return
        stage = "output validation"
        category_ids = {category["id"] for category in categories}
        uncategorized_id = next((category["id"] for category in categories
                                 if category["name"].casefold() == "uncategorized"), None)
        rows = []
        for item in parsed.transactions:
            row = item.model_dump()
            if row["amount_cents"] <= 0 or not row["description"].strip():
                raise ValueError("Invalid amount or description")
            if row["category_id"] not in category_ids:
                if uncategorized_id is None:
                    raise ValueError("AI returned an unknown category and Uncategorized is unavailable")
                logger.warning("AI returned unknown category; using Uncategorized")
                row["category_id"] = uncategorized_id
            rows.append(row)
        stage = "atomic database save"
        ids = add_transactions_once(message.chat_id, message.message_id, rows, message.text)
        if ids is None:
            logger.info("Skipped duplicate Telegram message")
            return
        logger.info("Saved %s transaction(s) from Telegram message", len(ids))
        category_names = {category["id"]: category["name"] for category in categories}
        details = []
        for transaction_id, row in zip(ids, rows):
            cents = row["amount_cents"]
            amount = f"${cents // 100}.{cents % 100:02d}"
            kind = row["transaction_type"].title()
            category_name = category_names[row["category_id"]]
            details.append(f"#{transaction_id} {kind}: {amount} — {row['description']} ({category_name})")
        await message.reply_text("Recorded:\n" + "\n".join(details))
    except Exception as exc:
        reason = getattr(exc, "orig", None)
        if reason is not None:
            logger.error("Could not process Telegram transaction message: stage=%s error_type=%s database_reason=%s",
                         stage, type(exc).__name__, str(reason))
        else:
            logger.error("Could not process Telegram transaction message: stage=%s error_type=%s",
                         stage, type(exc).__name__)
        await message.reply_text("I couldn’t process that message. Please try again or use /help.")
