from datetime import date
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Transaction, Category


with SessionLocal() as session:

    category = session.scalar(
        select(Category).where(
            Category.name == "Dining out"
        )
    )

    transaction = Transaction(
        category_id=category.id,
        amount_cents=1550,
        description="Lunch",
        date=date.today(),
        type="expense",
        original_message="15.50 lunch"
    )

    session.add(transaction)
    session.commit()

    print("Transaction saved!")