from datetime import date
from app.database import SessionLocal
from app.models import Transaction, Category, ProcessedTelegramMessage
from sqlalchemy import select, func


def add_transaction(
    amount_cents: int,
    description: str,
    category_id: int,
    transaction_date: date,
    transaction_type: str = "expense",
    original_message: str | None = None
) -> int:
    #Validate Amount
    if amount_cents <= 0:
        raise ValueError("Amount must be greater than zero.")
    
    with SessionLocal() as session:
        #Check if category exists
        category = session.scalar(
            select(Category).where(Category.id == category_id)
        )

        if not category:
            raise ValueError("Invalid category ID.")

        transaction = Transaction(
            category_id=category.id,
            amount_cents=amount_cents,
            description=description,
            date=transaction_date,
            type=transaction_type,
            original_message=original_message
        )

        session.add(transaction)
        session.commit()

        return transaction.id


def get_transaction(transaction_id: int) -> dict | None:
    with SessionLocal() as session:
        transaction = session.scalar(
            select(Transaction).where(Transaction.id == transaction_id)
        )

        if transaction:
            return {
                "id": transaction.id,
                "undo_token": transaction.undo_token,
                "category_id": transaction.category_id,
                "amount_cents": transaction.amount_cents,
                "description": transaction.description,
                "date": transaction.date.isoformat(),
                "type": transaction.type,
                "original_message": transaction.original_message,
                "created_at": transaction.created_at.isoformat(),
            }
        else:
            return None


def delete_transaction(transaction_id: int) -> bool:
    with SessionLocal() as session:
        transaction = session.scalar(
            select(Transaction).where(Transaction.id == transaction_id)
        )

        if transaction:
            session.delete(transaction)
            session.commit()
            return True
        else:
            return False


def delete_transaction_by_undo_token(undo_token: str) -> bool:
    if len(undo_token) != 32:
        return False
    with SessionLocal() as session:
        transaction = session.scalar(select(Transaction).where(Transaction.undo_token == undo_token))
        if transaction is None:
            return False
        session.delete(transaction)
        session.commit()
        return True


def get_transactions() -> list[dict]:
    with SessionLocal() as session:
        transactions = session.scalars(
            select(Transaction)
        ).all()

        return [
            {
                "id": tx.id,
                "undo_token": tx.undo_token,
                "category_id": tx.category_id,
                "amount_cents": tx.amount_cents,
                "description": tx.description,
                "date": tx.date.isoformat(),
                "type": tx.type,
                "original_message": tx.original_message,
                "created_at": tx.created_at.isoformat(),
            }
            for tx in transactions
        ]


def list_transactions(year: int | None = None, month: int | None = None,
                      category_id: int | None = None, transaction_type: str | None = None,
                      search: str | None = None, start_date: date | None = None,
                      end_date: date | None = None) -> list[dict]:
    statement = select(Transaction, Category.name, Category.color).join(Category).order_by(
        Transaction.date.desc(), Transaction.id.desc())
    if year is not None and month is not None:
        start = date(year, month, 1)
        end = date(year + (month == 12), month % 12 + 1, 1)
        statement = statement.where(Transaction.date >= start, Transaction.date < end)
    if start_date is not None:
        statement = statement.where(Transaction.date >= start_date)
    if end_date is not None:
        statement = statement.where(Transaction.date < end_date)
    if category_id is not None:
        statement = statement.where(Transaction.category_id == category_id)
    if transaction_type in {"expense", "income"}:
        statement = statement.where(Transaction.type == transaction_type)
    if search:
        statement = statement.where(Transaction.description.ilike(f"%{search.strip()}%"))
    with SessionLocal() as session:
        rows = session.execute(statement).all()
        return [{"id": tx.id, "category_id": tx.category_id, "category_name": name,
                 "category_color": color, "amount_cents": tx.amount_cents,
                 "description": tx.description, "date": tx.date.isoformat(),
                 "type": tx.type, "original_message": tx.original_message}
                for tx, name, color in rows]


def get_monthly_summary(year: int, month: int) -> dict:
    rows = list_transactions(year, month)
    income = sum(row["amount_cents"] for row in rows if row["type"] == "income")
    expenses = sum(row["amount_cents"] for row in rows if row["type"] == "expense")
    category_totals: dict[str, dict] = {}
    daily_totals: dict[str, int] = {}
    for row in rows:
        if row["type"] != "expense":
            continue
        category = category_totals.setdefault(row["category_name"],
            {"id": row["category_id"], "name": row["category_name"],
             "color": row["category_color"], "amount_cents": 0})
        category["amount_cents"] += row["amount_cents"]
        daily_totals[row["date"]] = daily_totals.get(row["date"], 0) + row["amount_cents"]
    days_in_month = (date(year + (month == 12), month % 12 + 1, 1) - date(year, month, 1)).days
    previous_year, previous_month = (year - 1, 12) if month == 1 else (year, month - 1)
    previous_rows = list_transactions(previous_year, previous_month)
    previous_income = sum(row["amount_cents"] for row in previous_rows if row["type"] == "income")
    previous_expenses = sum(row["amount_cents"] for row in previous_rows if row["type"] == "expense")
    previous_daily: dict[int, int] = {}
    for row in previous_rows:
        if row["type"] == "expense":
            day = int(row["date"][-2:])
            previous_daily[day] = previous_daily.get(day, 0) + row["amount_cents"]
    current_daily = {int(day[-2:]): cents for day, cents in daily_totals.items()}
    cumulative = []
    current_sum = previous_sum = 0
    for day in range(1, days_in_month + 1):
        current_sum += current_daily.get(day, 0)
        previous_sum += previous_daily.get(day, 0)
        cumulative.append({"day": day, "current_cents": current_sum, "previous_cents": previous_sum})
    trend_start_year, trend_start_month = year, month
    for _ in range(5):
        trend_start_year, trend_start_month = ((trend_start_year - 1, 12) if trend_start_month == 1
                                                else (trend_start_year, trend_start_month - 1))
    trends = []
    for _ in range(6):
        history = list_transactions(trend_start_year, trend_start_month)
        trends.append((sum(row["amount_cents"] for row in history if row["type"] == "income"),
                       sum(row["amount_cents"] for row in history if row["type"] == "expense")))
        trend_start_year, trend_start_month = ((trend_start_year + 1, 1) if trend_start_month == 12
                                                else (trend_start_year, trend_start_month + 1))
    highest_day = max(daily_totals, key=daily_totals.get) if daily_totals else None
    peak = max(daily_totals.values(), default=0)
    calendar_days = []
    for day in range(1, days_in_month + 1):
        iso_day = date(year, month, day).isoformat()
        cents = daily_totals.get(iso_day, 0)
        level = min(4, (cents * 4 + peak - 1) // peak) if cents and peak else 0
        calendar_days.append({"date": iso_day, "day": day, "amount_cents": cents, "level": level})
    category_expenses = sum(item["amount_cents"] for item in category_totals.values())
    for item in category_totals.values():
        item["percentage"] = item["amount_cents"] * 100 / category_expenses if category_expenses else 0
    active_days = [amount for amount in daily_totals.values() if amount]
    categories_sorted = sorted(category_totals.values(), key=lambda item: item["amount_cents"], reverse=True)
    return {"income_cents": income, "expense_cents": expenses,
            "remaining_cents": income - expenses,
            "savings_rate": ((income - expenses) / income * 100) if income > 0 else None,
            "category_totals": categories_sorted,
            "daily_totals": sorted(daily_totals.items()),
            "calendar_days": calendar_days,
            "calendar_leading_blanks": date(year, month, 1).weekday(),
            "cumulative": cumulative,
            "has_comparison_data": expenses > 0 or previous_expenses > 0,
            "previous_income_cents": previous_income,
            "previous_expense_cents": previous_expenses,
            "expense_change_cents": expenses - previous_expenses,
            "income_sparkline": [item[0] for item in trends],
            "expense_sparkline": [item[1] for item in trends],
            "transaction_count": len(rows),
            "average_daily_cents": expenses // len(active_days) if active_days else 0,
            "busiest_day": highest_day,
            "busiest_day_amount": daily_totals.get(highest_day, 0) if highest_day else 0,
            "top_category": categories_sorted[0] if categories_sorted else None,
            "uncategorized_count": sum(1 for row in rows if row["category_name"].casefold() == "uncategorized"),
            "recent_transactions": rows[:8]}


def add_transactions_once(chat_id: int, message_id: int, rows: list[dict], original_message: str) -> list[int] | None:
    """Save all parsed rows and their Telegram deduplication key in one commit."""
    with SessionLocal() as session:
        existing = session.scalar(select(ProcessedTelegramMessage).where(
            ProcessedTelegramMessage.chat_id == chat_id,
            ProcessedTelegramMessage.message_id == message_id,
        ))
        if existing:
            return None
        category_ids = {row["category_id"] for row in rows}
        valid_ids = set(session.scalars(select(Category.id).where(Category.id.in_(category_ids))).all())
        if valid_ids != category_ids:
            raise ValueError("Invalid category ID")
        if not rows:
            raise ValueError("No transactions to save")
        session.add(ProcessedTelegramMessage(chat_id=chat_id, message_id=message_id))
        transactions = [Transaction(category_id=row["category_id"], amount_cents=row["amount_cents"],
                                    description=row["description"], date=row["transaction_date"],
                                    type=row["transaction_type"], original_message=original_message)
                        for row in rows]
        session.add_all(transactions)
        session.commit()
        return [transaction.id for transaction in transactions]


def update_transaction(transaction_id: int, amount_cents: int | None = None,
                       description: str | None = None, category_id: int | None = None,
                       transaction_date: date | None = None,
                       transaction_type: str | None = None,
                       original_message: str | None = None) -> bool:
    if amount_cents is not None and amount_cents <= 0:
        raise ValueError("Amount must be greater than zero.")
    with SessionLocal() as session:
        transaction = session.get(Transaction, transaction_id)
        if transaction is None:
            return False
        if category_id is not None:
            if session.get(Category, category_id) is None:
                raise ValueError("Invalid category ID.")
            transaction.category_id = category_id
        for value, field in ((amount_cents, "amount_cents"), (description, "description"),
                             (transaction_date, "date"), (transaction_type, "type"),
                             (original_message, "original_message")):
            if value is not None:
                setattr(transaction, field, value)
        session.commit()
        return True


def get_transactions_by_month(year: int, month: int) -> list[dict]:
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    with SessionLocal() as session:
        rows = session.scalars(select(Transaction).where(
            Transaction.date >= start, Transaction.date < end
        ).order_by(Transaction.date, Transaction.id)).all()
        return [{"id": tx.id, "category_id": tx.category_id, "amount_cents": tx.amount_cents,
                 "description": tx.description, "date": tx.date.isoformat(), "type": tx.type,
                 "original_message": tx.original_message, "created_at": tx.created_at.isoformat()}
                for tx in rows]


def get_monthly_total(year: int, month: int) -> int:
    return sum(tx["amount_cents"] for tx in get_transactions_by_month(year, month)
               if tx["type"] == "expense")


def get_spending_by_category(year: int, month: int) -> dict[str, int]:
    totals: dict[str, int] = {}
    for tx in get_transactions_by_month(year, month):
        if tx["type"] == "expense":
            with SessionLocal() as session:
                category = session.get(Category, tx["category_id"])
                name = category.name if category else ""
            totals[name] = totals.get(name, 0) + tx["amount_cents"]
    return totals

