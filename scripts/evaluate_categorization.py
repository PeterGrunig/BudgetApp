"""Optional real-API category evaluation. Run with `uv run python scripts/evaluate_categorization.py`."""
import asyncio
import time
from datetime import date

from app.services.ai import parse_message
from app.services.categories import get_categories


CASES = [
    ("20 legos", "Hobbies"),
    ("Bought a LEGO set for $20", "Hobbies"),
    ("Spent 20 dollars on Lego", "Hobbies"),
    ("25 printer filament", "Hobbies"),
    ("30 on electronics for a personal project", "Hobbies"),
    ("30 on electronics for my class", "Education"),
    ("40 Costco gas", "Transportation"),
    ("40 Costco groceries", "Groceries"),
    ("40 Costco clothes", "Shopping"),
    ("15 lunch", "Dining out"),
    ("25 Amazon", "Uncategorized"),
]


async def main() -> None:
    categories = get_categories()
    by_id = {item["id"]: item["name"] for item in categories}
    correct = 0
    for message, expected in CASES:
        started = time.perf_counter()
        result = await parse_message(message, categories, date.today())
        elapsed = time.perf_counter() - started
        actual = by_id.get(result.transactions[0].category_id, "INVALID") if result.transactions else "NO TRANSACTION"
        passed = actual == expected
        correct += passed
        print(f"{message!r}: expected={expected} actual={actual} accuracy={int(passed)} response_time={elapsed:.2f}s")
    print(f"Overall categorization accuracy: {correct}/{len(CASES)} ({correct / len(CASES):.1%})")


if __name__ == "__main__":
    asyncio.run(main())
