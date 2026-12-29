from datetime import date
from decimal import Decimal, InvalidOperation
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from app.services.ai import parse_message
from app.services.budgets import (get_budget_settings, get_budget_status, get_category_budgets,
                                  get_current_period, get_period_for_date,
                                  get_period_summary, get_local_today)
from app.services.categories import get_categories
from app.services.category_preferences import get_category_preferences
from app.services.transactions import (add_transaction, add_transactions_once, delete_transaction,
    delete_transaction_by_undo_token, get_transaction, get_transactions)

logger = logging.getLogger(__name__)


def _today() -> date:
    return get_local_today()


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
            "/recent — show the 10 most recent transactions\n/delete <transaction_id> — delete a transaction\n"
            "/budget [category] — show current biweekly budget balances"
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
    transaction_date = _today()
    try:
        transaction_id = add_transaction(cents, description, category_id, transaction_date)
    except ValueError:
        await update.effective_message.reply_text("That category does not exist. Use /categories to see valid IDs.")
        return
    confirmation = f"Expense recorded (transaction ID {transaction_id})."
    budget_lines = _budget_lines([{
        "category_id": category_id,
        "transaction_date": transaction_date,
        "transaction_type": "expense",
    }])
    if budget_lines:
        confirmation += "\n" + "\n".join(budget_lines)
    await update.effective_message.reply_text(
        confirmation, reply_markup=_undo_markup([transaction_id])
    )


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


def _money(cents: int) -> str:
    return f"${abs(cents) // 100}.{abs(cents) % 100:02d}"


def _short_date(day: date) -> str:
    return day.strftime("%b %d").replace(" 0", " ")


def _long_date(day: date) -> str:
    return day.strftime("%b %d, %Y").replace(" 0", " ")


def _undo_markup(transaction_ids: list[int]) -> InlineKeyboardMarkup | None:
    buttons = []
    for transaction_id in transaction_ids:
        row = get_transaction(transaction_id)
        if row and row.get("undo_token"):
            buttons.append([InlineKeyboardButton(f"Undo #{transaction_id}",
                                                 callback_data=f"undo:{row['undo_token']}")])
    return InlineKeyboardMarkup(buttons) if buttons else None


def _budget_lines(rows: list[dict]) -> list[str]:
    """Return concise post-commit balance lines, isolating lookup failures."""
    expenses = [row for row in rows if row["transaction_type"] == "expense"]
    if not expenses:
        return []

    try:
        settings = get_budget_settings()
    except Exception as exc:
        logger.warning("Budget confirmation lookup failed: stage=settings error_type=%s",
                       type(exc).__name__)
        return ["Budget remaining is temporarily unavailable."]
    if settings.get("budget_status") != "active":
        return []

    before_tracking = [row for row in expenses
                       if row["transaction_date"] < settings["tracking_start_date"]]
    expenses = [row for row in expenses
                if row["transaction_date"] >= settings["tracking_start_date"]]
    lines = []
    if before_tracking:
        start_label = _long_date(settings["tracking_start_date"])
        lines.append(f"Budget tracking starts {start_label}; this expense is before tracking.")
    if not expenses:
        return lines

    grouped: dict[tuple[int, date], dict] = {}
    for row in expenses:
        try:
            period_start = get_period_for_date(row["transaction_date"])["start_date"]
        except Exception:
            period_start = None
        key = (row["category_id"], period_start)
        grouped.setdefault(key, row)

    try:
        budgets = get_category_budgets()
    except Exception as exc:
        logger.warning("Budget confirmation lookup failed: stage=category budgets error_type=%s",
                       type(exc).__name__)
        return ["Budget remaining is temporarily unavailable."]

    active_ids = {item["category_id"] for item in budgets if item["active"]}
    relevant = [(key, row) for key, row in grouped.items() if key[0] in active_ids]
    if not relevant:
        return []

    try:
        current_period = get_current_period(_today())
    except Exception as exc:
        logger.warning("Budget confirmation lookup failed: stage=current period error_type=%s",
                       type(exc).__name__)
        return ["Budget remaining is temporarily unavailable."]

    summaries: dict[date, dict] = {}
    failed_starts: set[date | None] = set()
    for (category_id, period_start), row in relevant:
        if period_start is None:
            lines.append("Budget remaining is temporarily unavailable.")
            continue
        if period_start not in summaries and period_start not in failed_starts:
            try:
                summaries[period_start] = get_period_summary(period_start)
            except Exception as exc:
                failed_starts.add(period_start)
                logger.warning("Budget confirmation lookup failed: stage=period summary error_type=%s",
                               type(exc).__name__)
        summary = summaries.get(period_start)
        if summary is None:
            lines.append("Budget remaining is temporarily unavailable.")
            continue

        item = next((entry for entry in summary["categories"]
                     if entry["category_id"] == category_id), None)
        # A category without an allocation snapshot in this pay period was not
        # budgeted for that period, so retain the normal transaction confirmation.
        if item is None:
            continue
        name = item["category_name"]
        start = item["period_start"]
        end = item["period_end"]
        period_label = ""
        if start < current_period["start_date"]:
            period_label = f"Previous pay period ({_short_date(start)}–{_short_date(end - date.resolution)}): "
        remaining = item["remaining_cents"]
        if remaining < 0:
            balance = f"{_money(remaining)} over budget in {name}."
        else:
            suffix = ", including rollover" if item["rollover_cents"] > 0 else ""
            balance = f"{_money(remaining)} remaining in {name}{suffix}."
        lines.append(period_label + balance)
    return lines


async def budget_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    try:
        settings = get_budget_settings()
        status = get_budget_status()
    except Exception as exc:
        logger.warning("Budget command lookup failed: stage=settings error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("Budget information is temporarily unavailable.")
        return
    today = _today()
    if status["status"] == "inactive":
        await update.effective_message.reply_text("Budgeting has not been activated yet.")
        return
    if status["status"] == "scheduled" and today < settings["tracking_start_date"]:
        await update.effective_message.reply_text(
            f"Budgeting is scheduled to start {_long_date(settings['tracking_start_date'])}.")
        return
    if today < settings["tracking_start_date"]:
        await update.effective_message.reply_text(
            f"Budget tracking starts {_long_date(settings['tracking_start_date'])}. "
            "Current balances will be available then."
        )
        return
    try:
        period = get_current_period(today)
        summary = get_period_summary(period)
        budgets = get_category_budgets()
    except Exception as exc:
        logger.warning("Budget command lookup failed: error_type=%s", type(exc).__name__)
        await update.effective_message.reply_text("Budget information is temporarily unavailable.")
        return

    active_ids = {item["category_id"] for item in budgets if item["active"]}
    rows = [item for item in summary["categories"] if item["category_id"] in active_ids]
    period = summary["period"]
    days_remaining = max(0, (period["end_date"] - today).days)
    args = getattr(context, "args", [])
    requested_name = " ".join(args).strip().casefold()
    if requested_name:
        match = next((item for item in rows if item["category_name"].casefold() == requested_name), None)
        if match is None:
            known = {item["category_name"].casefold() for item in budgets}
            if requested_name not in known:
                await update.effective_message.reply_text("Category not found. Use /categories to see category names.")
            else:
                await update.effective_message.reply_text("That category does not have an active budget.")
            return
        text = (f"{match['category_name']} budget ({_short_date(period['start_date'])}–"
                f"{_short_date(period['end_date'] - date.resolution)})\n"
                f"Base allocation: {_money(match['base_allocation_cents'])}\n"
                f"Rollover: {_signed_money(match['rollover_cents'])}\n"
                f"Total available: {_money(match['available_cents'])}\n"
                f"Amount spent: {_money(match['spending_cents'])}\n"
                f"{_remaining_text(match['remaining_cents'], match['category_name'])}")
        await update.effective_message.reply_text(text)
        return

    lines = [f"Pay period: {_short_date(period['start_date'])}–{_short_date(period['end_date'] - date.resolution)}",
             f"{days_remaining} day(s) until the next pay period"]
    if rows:
        for item in rows:
            lines.append(_remaining_text(item["remaining_cents"], item["category_name"]))
        lines.append(f"Total remaining: {_signed_money(sum(item['remaining_cents'] for item in rows))}")
    else:
        lines.append("No active category budgets.")
    await update.effective_message.reply_text("\n".join(lines))


def _signed_money(cents: int) -> str:
    return ("-" if cents < 0 else "") + _money(cents)


def _remaining_text(cents: int, category_name: str) -> str:
    if cents < 0:
        return f"{_money(cents)} over budget in {category_name}."
    return f"{_money(cents)} remaining in {category_name}."


async def undo_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update, context):
        return
    query = update.callback_query
    if query is None or not query.data or not query.data.startswith("undo:"):
        return
    token = query.data.split(":", 1)[1]
    if len(token) != 32 or any(char not in "0123456789abcdef" for char in token):
        await query.answer("Invalid undo request.", show_alert=True)
        return
    if delete_transaction_by_undo_token(token):
        await query.answer("Transaction removed.")
        remaining_rows = []
        markup = getattr(query.message, "reply_markup", None)
        if markup is not None:
            for button_row in markup.inline_keyboard:
                filtered = [button for button in button_row if button.callback_data != query.data]
                if filtered:
                    remaining_rows.append(filtered)
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup(remaining_rows) if remaining_rows else None
        )
    else:
        await query.answer("Transaction was already removed.")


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
        parsed = await parse_message(message.text, categories, _today(), preferences)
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
        confirmation = "Recorded:\n" + "\n".join(details)
        try:
            budget_lines = _budget_lines(rows)
        except Exception as exc:
            logger.warning("Budget confirmation lookup failed: stage=confirmation error_type=%s",
                           type(exc).__name__)
            budget_lines = ["Budget remaining is temporarily unavailable."]
        if budget_lines:
            confirmation += "\n" + "\n".join(budget_lines)
        await message.reply_text(confirmation, reply_markup=_undo_markup(ids))
    except Exception as exc:
        reason = getattr(exc, "orig", None)
        if reason is not None:
            logger.error("Could not process Telegram transaction message: stage=%s error_type=%s database_reason=%s",
                         stage, type(exc).__name__, str(reason))
        else:
            logger.error("Could not process Telegram transaction message: stage=%s error_type=%s",
                         stage, type(exc).__name__)
        await message.reply_text("I couldn’t process that message. Please try again or use /help.")
