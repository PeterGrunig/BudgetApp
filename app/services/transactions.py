from datetime import date
from app.database import SessionLocal
from app.models import Transaction, Category, ProcessedTelegramMessage
from sqlalchemy import select
from sqlalchemy import func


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


def get_transactions() -> list[dict]:
    with SessionLocal() as session:
        transactions = session.scalars(
            select(Transaction)
        ).all()

        return [
            {
                "id": tx.id,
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

