"""Biweekly rollover budget services. Amounts are always integer cents.

Configuration environment variables: BUDGET_ANCHOR_DATE and
BUDGET_TRACKING_START_DATE (ISO dates), plus BUDGET_TIMEZONE (IANA name).
The default dates are test values and must be changed to an actual payday before use.
"""
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, case, select, func
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from app.database import SessionLocal, engine
from app.models import (BudgetAllocation, BudgetPeriod, BudgetSettings,
                        Category, CategoryBudget, Transaction)

PERIOD_DAYS = 14
DEFAULT_ALLOCATION_CENTS = 10_000
TEST_ANCHOR_DATE = date(2027, 1, 1)


def _initial_values(auto_seed_defaults: bool = False) -> dict:
    anchor = date.fromisoformat(os.getenv("BUDGET_ANCHOR_DATE", TEST_ANCHOR_DATE.isoformat()))
    tracking = date.fromisoformat(os.getenv("BUDGET_TRACKING_START_DATE", anchor.isoformat()))
    timezone_name = os.getenv("BUDGET_TIMEZONE", "America/Denver")
    _validate_period_dates(anchor, tracking)
    _timezone(timezone_name)
    return {"id": 1, "anchor_date": anchor, "tracking_start_date": tracking,
            "timezone_name": timezone_name, "period_days": PERIOD_DAYS,
            "opening_unallocated_cents": 0, "auto_seed_defaults": auto_seed_defaults,
            "budget_status": "inactive", "activation_include_history": False}


def _timezone(name: str):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        if name in {"UTC", "Etc/UTC"}:
            return timezone.utc
        raise ValueError(f"Timezone '{name}' is not available; install tzdata or choose an installed IANA timezone") from exc


def _validate_period_dates(anchor: date, tracking: date) -> None:
    if (tracking - anchor).days % PERIOD_DAYS:
        raise ValueError("Tracking start date must align with the 14-day payday schedule")


def _settings_dict(settings: BudgetSettings) -> dict:
    return {"id": settings.id, "anchor_date": settings.anchor_date,
            "tracking_start_date": settings.tracking_start_date,
            "timezone_name": settings.timezone_name, "period_days": PERIOD_DAYS,
            "opening_unallocated_cents": settings.opening_unallocated_cents,
            "auto_seed_defaults": settings.auto_seed_defaults,
            "budget_status": settings.budget_status,
            "activation_include_history": settings.activation_include_history}


def initialize_budget_configuration(bind=engine, seed_defaults: bool | None = None) -> dict:
    """Ensure setup settings exist. Default allocations are never seeded implicitly."""
    factory = SessionLocal if bind is engine else sessionmaker(bind=bind)
    with factory.begin() as session:
        if session.get(BudgetSettings, 1) is None:
            initial = _initial_values(auto_seed_defaults=False)
            session.execute(insert(BudgetSettings).values(**initial)
                            .on_conflict_do_nothing(index_elements=["id"]))
        settings = session.get(BudgetSettings, 1)
        if seed_defaults is not None:
            settings.auto_seed_defaults = seed_defaults
        if seed_defaults is True:
            for category_id, name in session.execute(select(Category.id, Category.name)
                    .where(Category.archived.is_(False))).all():
                if name.casefold() not in {"income", "uncategorized"}:
                    session.execute(insert(CategoryBudget).values(category_id=category_id,
                        allocation_cents=DEFAULT_ALLOCATION_CENTS, active=True)
                        .on_conflict_do_nothing(index_elements=["category_id"]))
        return _settings_dict(settings)


def get_budget_settings() -> dict:
    with SessionLocal() as session:
        settings = session.get(BudgetSettings, 1)
    if settings is None:
        return initialize_budget_configuration()
    return _settings_dict(settings)


def update_budget_settings(anchor_date: date | None = None,
                           tracking_start_date: date | None = None,
                           timezone_name: str | None = None,
                           opening_unallocated_cents: int | None = None) -> dict:
    current = get_budget_settings()
    anchor = anchor_date or current["anchor_date"]
    tracking = tracking_start_date or current["tracking_start_date"]
    timezone_name = timezone_name or current["timezone_name"]
    if opening_unallocated_cents is not None and (
        not isinstance(opening_unallocated_cents, int) or isinstance(opening_unallocated_cents, bool)
    ):
        raise ValueError("Opening unallocated balance must be integer cents")
    _validate_period_dates(anchor, tracking)
    _timezone(timezone_name)
    with SessionLocal.begin() as session:
        has_periods = session.scalar(select(BudgetPeriod.id).limit(1)) is not None
        if has_periods and (anchor != current["anchor_date"] or tracking != current["tracking_start_date"]):
            raise ValueError("Anchor and tracking dates cannot change after budget periods have been created")
        settings = session.get(BudgetSettings, 1)
        settings.anchor_date = anchor
        settings.tracking_start_date = tracking
        settings.timezone_name = timezone_name
        if opening_unallocated_cents is not None:
            settings.opening_unallocated_cents = opening_unallocated_cents
    return get_budget_settings()


def _local_today(settings: dict) -> date:
    return datetime.now(_timezone(settings["timezone_name"])).date()


def _period_start(day: date, settings: dict) -> date:
    if day < settings["tracking_start_date"]:
        raise ValueError("Date is before budget tracking start")
    elapsed = (day - settings["anchor_date"]).days
    start = settings["anchor_date"] + timedelta(days=(elapsed // PERIOD_DAYS) * PERIOD_DAYS)
    if start < settings["tracking_start_date"]:
        raise ValueError("Date is before budget tracking start")
    return start


def _period_dict(start: date, end: date, period_id: int | None = None) -> dict:
    return {"id": period_id, "start_date": start, "end_date": end}


def get_period_for_date(day: date) -> dict:
    settings = get_budget_settings()
    start = _period_start(day, settings)
    with SessionLocal() as session:
        period = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
    return _period_dict(start, start + timedelta(days=PERIOD_DAYS), period.id if period else None)


def get_current_period(today: date | None = None) -> dict:
    settings = get_budget_settings()
    return get_period_for_date(today or _local_today(settings))


def get_previous_period(period: date | dict) -> dict | None:
    start = period if isinstance(period, date) else period["start_date"]
    settings = get_budget_settings()
    previous = start - timedelta(days=PERIOD_DAYS)
    if previous < settings["tracking_start_date"]:
        return None
    with SessionLocal() as session:
        row = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == previous))
    return _period_dict(previous, start, row.id if row else None)


def get_next_period(period: date | dict) -> dict:
    start = period if isinstance(period, date) else period["start_date"]
    next_start = start + timedelta(days=PERIOD_DAYS)
    with SessionLocal() as session:
        row = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == next_start))
    return _period_dict(next_start, next_start + timedelta(days=PERIOD_DAYS), row.id if row else None)


def get_category_budgets() -> list[dict]:
    with SessionLocal() as session:
        rows = session.execute(select(CategoryBudget, Category.name).join(Category)
                                .where(Category.archived.is_(False))
                                .order_by(Category.name)).all()
        return [{"id": budget.id, "category_id": budget.category_id, "category_name": name,
                 "allocation_cents": budget.allocation_cents, "active": budget.active}
                for budget, name in rows]


def get_expense_budget_configurations() -> list[dict]:
    """Return all non-archived expense categories with optional default budgets."""
    with SessionLocal() as session:
        rows = session.execute(select(Category, CategoryBudget).outerjoin(
            CategoryBudget, CategoryBudget.category_id == Category.id)
            .where(Category.archived.is_(False), Category.name.ilike("income") == False)
            .order_by(Category.name)).all()
        return [{"category_id": category.id, "category_name": category.name,
                 "color": category.color,
                 "allocation_cents": budget.allocation_cents if budget else 0,
                 "active": budget.active if budget else False}
                for category, budget in rows]


def set_category_budget(category_id: int, allocation_cents: int, active: bool = True) -> dict:
    if allocation_cents < 0:
        raise ValueError("Allocation cannot be negative")
    with SessionLocal.begin() as session:
        category = session.get(Category, category_id)
        if category is None or category.name.casefold() == "income" or category.archived:
            raise ValueError("Unknown or non-expense category")
        budget = session.scalar(select(CategoryBudget).where(CategoryBudget.category_id == category_id))
        if budget is None:
            budget = CategoryBudget(category_id=category_id, allocation_cents=allocation_cents, active=active)
            session.add(budget)
        else:
            budget.allocation_cents = allocation_cents
            budget.active = active
    return next(item for item in get_category_budgets() if item["category_id"] == category_id)


def _ensure_period(session: Session, start: date) -> BudgetPeriod:
    end = start + timedelta(days=PERIOD_DAYS)
    result = session.execute(insert(BudgetPeriod).values(start_date=start, end_date=end)
                             .on_conflict_do_nothing(index_elements=["start_date"]))
    period = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
    # A period's allocations are a snapshot. Repeated initialization must not
    # add newly created/activated defaults to a historical period.
    if result.rowcount:
        configured = session.execute(select(CategoryBudget.category_id, CategoryBudget.allocation_cents,
                CategoryBudget.active).join(Category).where(
                    Category.name.ilike("income") == False)).all()
        previous_members = set(session.scalars(select(BudgetAllocation.category_id).join(BudgetPeriod)
                .where(BudgetPeriod.start_date < start).distinct()).all())
        for category_id, amount, active in configured:
            if not active and category_id not in previous_members:
                continue
            session.execute(insert(BudgetAllocation).values(period_id=period.id,
                category_id=category_id, allocation_cents=amount if active else 0)
                .on_conflict_do_nothing(index_elements=["period_id", "category_id"]))
    return period


def ensure_periods_initialized(as_of: date | None = None) -> list[dict]:
    settings = get_budget_settings()
    today = as_of or _local_today(settings)
    if settings["budget_status"] == "inactive":
        return []
    if settings["budget_status"] == "scheduled" and today < settings["tracking_start_date"]:
        return []
    if settings["budget_status"] == "scheduled":
        with SessionLocal.begin() as session:
            row = session.get(BudgetSettings, 1)
            if row.budget_status == "scheduled":
                preview = _setup_preview_in_session(session, row.opening_unallocated_cents,
                    row.tracking_start_date, row.activation_include_history)
                row.budget_status = "active"
                row.opening_unallocated_cents = preview["starting_funding_cents"]
        settings = get_budget_settings()
    if today < settings["tracking_start_date"]:
        return []
    target = _period_start(today, settings)
    initialize_budget_configuration()
    starts = []
    current = settings["tracking_start_date"]
    while current <= target:
        starts.append(current)
        current += timedelta(days=PERIOD_DAYS)
    with SessionLocal.begin() as session:
        for start in starts:
            _ensure_period(session, start)
        periods = session.scalars(select(BudgetPeriod).where(
            BudgetPeriod.start_date >= settings["tracking_start_date"],
            BudgetPeriod.start_date <= target).order_by(BudgetPeriod.start_date)).all()
        return [_period_dict(item.start_date, item.end_date, item.id) for item in periods]


def _resolve_period_start(period: date | dict | int) -> date:
    if isinstance(period, date):
        return period
    if isinstance(period, dict):
        return period["start_date"]
    with SessionLocal() as session:
        row = session.get(BudgetPeriod, period)
        if row is None:
            raise ValueError("Unknown budget period")
        return row.start_date


def get_period_allocation(period: date | dict | int, category_id: int) -> int | None:
    start = _resolve_period_start(period)
    with SessionLocal() as session:
        budget_period = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
        if budget_period is None:
            return None
        allocation = session.scalar(select(BudgetAllocation.allocation_cents).where(
            BudgetAllocation.period_id == budget_period.id, BudgetAllocation.category_id == category_id))
        return allocation


def set_period_allocation(period_start: date, category_id: int, allocation_cents: int) -> int:
    if allocation_cents < 0:
        raise ValueError("Allocation cannot be negative")
    settings = get_budget_settings()
    if settings["budget_status"] != "active":
        raise ValueError("Period allocations can only be changed after budgeting is active")
    if period_start < settings["tracking_start_date"] or (period_start - settings["anchor_date"]).days % PERIOD_DAYS:
        raise ValueError("Period start must align with the configured 14-day schedule")
    with SessionLocal.begin() as session:
        category = session.get(Category, category_id)
        if category is None or category.name.casefold() == "income":
            raise ValueError("Unknown or non-expense category")
        period = _ensure_period(session, period_start)
        allocation = session.scalar(select(BudgetAllocation).where(
            BudgetAllocation.period_id == period.id, BudgetAllocation.category_id == category_id))
        if allocation is None:
            allocation = BudgetAllocation(period_id=period.id, category_id=category_id,
                                          allocation_cents=allocation_cents)
            session.add(allocation)
        else:
            allocation.allocation_cents = allocation_cents
    return allocation_cents


def get_category_spending(category_id: int, period: date | dict | int) -> int:
    start = _resolve_period_start(period)
    end = start + timedelta(days=PERIOD_DAYS)
    with SessionLocal() as session:
        return session.scalar(select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
            Transaction.category_id == category_id, Transaction.type == "expense",
            Transaction.date >= start, Transaction.date < end)) or 0


def _period_remaining_by_category(start: date) -> dict[int, int]:
    settings = get_budget_settings()
    if start < settings["tracking_start_date"] or (start - settings["anchor_date"]).days % PERIOD_DAYS:
        raise ValueError("Date is not a tracked period start")
    with SessionLocal() as session:
        target = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
        if target is None:
            raise ValueError("Budget period has not been initialized")
        periods = session.scalars(select(BudgetPeriod).where(
            BudgetPeriod.start_date >= settings["tracking_start_date"],
            BudgetPeriod.start_date <= start).order_by(BudgetPeriod.start_date)).all()
        category_ids = session.scalars(select(BudgetAllocation.category_id).join(BudgetPeriod)
            .where(BudgetPeriod.start_date <= start).distinct()).all()
        result = {}
        for category_id in category_ids:
            rollover = 0
            enrolled = False
            for period in periods:
                allocation = session.scalar(select(BudgetAllocation.allocation_cents).where(
                    BudgetAllocation.period_id == period.id,
                    BudgetAllocation.category_id == category_id))
                if allocation is not None:
                    enrolled = True
                if not enrolled:
                    continue
                spent = session.scalar(select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
                    Transaction.category_id == category_id, Transaction.type == "expense",
                    Transaction.date >= period.start_date, Transaction.date < period.end_date)) or 0
                rollover = allocation + rollover - spent if allocation is not None else rollover - spent
            result[category_id] = rollover
        return result


def get_category_rollover(category_id: int, period: date | dict | int) -> int:
    start = _resolve_period_start(period)
    settings = get_budget_settings()
    if start == settings["tracking_start_date"]:
        return 0
    previous_start = start - timedelta(days=PERIOD_DAYS)
    ensure_periods_initialized(as_of=previous_start + timedelta(days=PERIOD_DAYS - 1))
    return _period_remaining_by_category(previous_start).get(category_id, 0)


def get_category_remaining(category_id: int, period: date | dict | int) -> int:
    start = _resolve_period_start(period)
    allocation = get_period_allocation(start, category_id)
    if allocation is None:
        # Once an envelope exists, a later period without a snapshot preserves it at zero allocation.
        historical = _period_remaining_by_category(start - timedelta(days=PERIOD_DAYS)).get(category_id, 0) if start > get_budget_settings()["tracking_start_date"] else 0
        with SessionLocal() as session:
            existed = session.scalar(select(BudgetAllocation.id).join(BudgetPeriod).where(
                BudgetAllocation.category_id == category_id, BudgetPeriod.start_date <= start).limit(1))
        if not existed:
            raise ValueError("Category has no budget envelope")
        allocation = 0
        return historical - get_category_spending(category_id, start)
    return allocation + get_category_rollover(category_id, start) - get_category_spending(category_id, start)


def get_period_summary(period: date | dict | int | None = None) -> dict:
    if period is None:
        selected = get_current_period()
        start = selected["start_date"]
    elif isinstance(period, date):
        start = get_period_for_date(period)["start_date"]
    else:
        start = _resolve_period_start(period)
    settings = get_budget_settings()
    if start > _period_start(_local_today(settings), settings):
        raise ValueError("Future budget periods are not initialized")
    ensure_periods_initialized(as_of=start + timedelta(days=PERIOD_DAYS - 1))
    with SessionLocal() as session:
        row = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
        pairs = session.execute(select(BudgetAllocation.category_id, Category.name, Category.color)
            .join(BudgetPeriod, BudgetPeriod.id == BudgetAllocation.period_id)
            .join(Category, Category.id == BudgetAllocation.category_id)
            .where(BudgetPeriod.start_date <= start).distinct().order_by(Category.name)).all()
        ids = [category_id for category_id, _, _ in pairs]
        names = {category_id: (name, color) for category_id, name, color in pairs}
        allocations = {category_id: session.scalar(select(BudgetAllocation).where(
            BudgetAllocation.period_id == row.id, BudgetAllocation.category_id == category_id))
            for category_id in ids}
    summaries = []
    for category_id in ids:
        allocation = allocations[category_id]
        name, color = names[category_id]
        base = allocation.allocation_cents if allocation else 0
        rollover = get_category_rollover(category_id, start)
        spent = get_category_spending(category_id, start)
        available = base + rollover
        remaining = available - spent
        summaries.append({"category_id": category_id, "category_name": name, "category_color": color,
                          "period_start": start, "period_end": start + timedelta(days=PERIOD_DAYS),
                          "base_allocation_cents": base,
                          "rollover_cents": rollover, "available_cents": available,
                          "spending_cents": spent, "remaining_cents": remaining,
                          "over_budget": remaining < 0,
                          "progress_percent": min(100, max(0, round(spent * 100 / available))) if available > 0 else 0})
    return {"period": _period_dict(start, start + timedelta(days=PERIOD_DAYS), row.id),
            "categories": summaries}


def get_local_today() -> date:
    return _local_today(get_budget_settings())


def get_budget_status() -> dict:
    settings = get_budget_settings()
    today = _local_today(settings)
    if settings["budget_status"] == "active" and today >= settings["tracking_start_date"]:
        next_payday = _period_start(today, settings) + timedelta(days=PERIOD_DAYS)
    else:
        next_payday = settings["tracking_start_date"] if settings["budget_status"] == "scheduled" else None
    return {"status": settings["budget_status"], "start_date": settings["tracking_start_date"],
            "next_payday": next_payday}


def get_setup_preview(include_pre_activation_history: bool | None = None,
                      activation_date: date | None = None) -> dict:
    settings = get_budget_settings()
    cutoff = activation_date or settings["tracking_start_date"]
    with SessionLocal() as session:
        return _setup_preview_in_session(session, settings["opening_unallocated_cents"],
                                         cutoff, include_pre_activation_history)


def _setup_preview_in_session(session: Session, opening_cents: int, cutoff: date,
                              include_pre_activation_history: bool | None,
                              allocation_overrides: dict[int, int] | None = None) -> dict:
    totals = session.execute(select(
            func.coalesce(func.sum(case((Transaction.type == "income", Transaction.amount_cents), else_=0)), 0),
            func.coalesce(func.sum(case((Transaction.type == "expense", Transaction.amount_cents), else_=0)), 0),
        ).where(Transaction.date < cutoff)).one()
    if allocation_overrides is None:
        planned = session.scalar(select(func.coalesce(func.sum(CategoryBudget.allocation_cents), 0))
                .where(CategoryBudget.active.is_(True))) or 0
    else:
        planned = sum(allocation_overrides.values())
    day_rows = session.execute(select(Transaction.category_id, Transaction.amount_cents,
                Transaction.type).where(Transaction.date == cutoff)).all()
    budgeted_ids = (set(session.scalars(select(CategoryBudget.category_id).where(
            CategoryBudget.active.is_(True))).all()) if allocation_overrides is None else
            {category_id for category_id, amount in allocation_overrides.items() if amount > 0})
    income, expenses = totals
    include = include_pre_activation_history if include_pre_activation_history is not None else opening_cents == 0
    history_net = income - expenses if include else 0
    starting = opening_cents + history_net
    today_income = sum(amount for _, amount, kind in day_rows if kind == "income")
    today_unbudgeted = sum(amount for category_id, amount, kind in day_rows
                           if kind == "expense" and category_id not in budgeted_ids)
    before_allocation = starting + today_income - today_unbudgeted
    projected = before_allocation - planned
    return {"opening_unallocated_cents": opening_cents,
            "eligible_income_cents": income, "eligible_expenses_cents": expenses,
            "history_included": include, "starting_funding_cents": starting,
            "activation_date_income_cents": today_income,
            "activation_date_unbudgeted_expenses_cents": today_unbudgeted,
            "activation_date_expenses": [{"category_id": category_id, "amount_cents": amount}
                for category_id, amount, kind in day_rows if kind == "expense"],
            "first_allocation_cents": planned, "remaining_unallocated_cents": starting - planned,
            "funding_before_allocation_cents": before_allocation,
            "projected_unallocated_cents": projected}


def preview_budget_setup(start_date: date, allocations: dict[int, int],
                         opening_unallocated_cents: int = 0) -> dict:
    """Preview submitted setup values without writing configuration or periods."""
    if (not isinstance(opening_unallocated_cents, int)
            or isinstance(opening_unallocated_cents, bool) or opening_unallocated_cents < 0):
        raise ValueError("Starting unallocated funds must be non-negative integer cents")
    if not isinstance(allocations, dict):
        raise ValueError("Category allotments are invalid")
    for category_id, amount in allocations.items():
        if (not isinstance(category_id, int) or isinstance(category_id, bool)
                or not isinstance(amount, int) or isinstance(amount, bool) or amount < 0):
            raise ValueError("Category allotments must be non-negative integer cents")
    with SessionLocal() as session:
        category_ids = set(session.scalars(select(Category.id).where(
            Category.archived.is_(False), Category.name.ilike("income") == False)).all())
        if set(allocations) != category_ids:
            raise ValueError("Category list changed. Reload setup and try again.")
        return _setup_preview_in_session(session, opening_unallocated_cents, start_date,
                                         opening_unallocated_cents == 0, allocations)


def get_unbudgeted_category_spending(period: date | dict | int) -> list[dict]:
    """Return per-category expenses with no envelope membership in the period."""
    start = _resolve_period_start(period)
    with SessionLocal() as session:
        period_row = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
        if period_row is None:
            return []
        enrolled = set(session.scalars(select(BudgetAllocation.category_id).join(BudgetPeriod)
            .where(BudgetPeriod.start_date <= start)).all())
        rows = session.execute(select(Category.id, Category.name, Category.color,
                func.coalesce(func.sum(Transaction.amount_cents), 0))
            .join(Transaction, Transaction.category_id == Category.id)
            .where(Transaction.type == "expense", Transaction.date >= period_row.start_date,
                   Transaction.date < period_row.end_date, Category.id.not_in(enrolled))
            .group_by(Category.id, Category.name, Category.color).order_by(Category.name)).all()
        return [{"category_id": category_id, "category_name": name, "color": color,
                 "spending_cents": amount} for category_id, name, color, amount in rows]


def _activate(start_date: date, include_pre_activation_history: bool | None, scheduled: bool) -> dict:
    settings = get_budget_settings()
    today = _local_today(settings)
    if scheduled and start_date < today:
        raise ValueError("Scheduled start date must be today or later")
    if not scheduled and start_date != today:
        raise ValueError("Activation start date must be today; use scheduling for a future date")
    _validate_period_dates(start_date, start_date)
    with SessionLocal.begin() as session:
        row = session.get(BudgetSettings, 1)
        if row.budget_status == "active":
            return _settings_dict(row)
        preview = _setup_preview_in_session(session, row.opening_unallocated_cents,
                                            start_date, include_pre_activation_history)
        row.anchor_date = start_date
        row.tracking_start_date = start_date
        row.budget_status = "scheduled" if scheduled and start_date > today else "active"
        row.activation_include_history = preview["history_included"]
        if row.budget_status == "active":
            row.opening_unallocated_cents = preview["starting_funding_cents"]
            _ensure_period(session, start_date)
    return get_budget_settings()


def activate_budgeting(start_date: date | None = None,
                       include_pre_activation_history: bool | None = None) -> dict:
    return _activate(start_date or get_local_today(), include_pre_activation_history, False)


def schedule_budget_activation(start_date: date,
                               include_pre_activation_history: bool | None = None) -> dict:
    return _activate(start_date, include_pre_activation_history, True)


def start_budgeting_with_configuration(start_date: date, allocations: dict[int, int],
                                       opening_unallocated_cents: int = 0) -> dict:
    """Save setup and start or schedule its first allocation atomically."""
    settings = get_budget_settings()
    today = _local_today(settings)
    if settings["budget_status"] != "inactive":
        raise ValueError("Budgeting has already been started or scheduled")
    if start_date < today:
        raise ValueError("First payday cannot be in the past")
    if not isinstance(opening_unallocated_cents, int) or isinstance(opening_unallocated_cents, bool):
        raise ValueError("Opening unallocated balance must be integer cents")
    if opening_unallocated_cents < 0:
        raise ValueError("Starting unallocated funds cannot be negative")
    if not isinstance(allocations, dict):
        raise ValueError("Category allotments are invalid")
    for category_id, amount in allocations.items():
        if (not isinstance(category_id, int) or isinstance(category_id, bool)
                or not isinstance(amount, int) or isinstance(amount, bool) or amount < 0):
            raise ValueError("Category allotments must be non-negative integer cents")
    _validate_period_dates(start_date, start_date)

    with SessionLocal.begin() as session:
        row = session.get(BudgetSettings, 1)
        if row.budget_status != "inactive":
            raise ValueError("Budgeting has already been started or scheduled")
        categories = {item.id: item for item in session.scalars(select(Category).where(
            Category.archived.is_(False), Category.name.ilike("income") == False)).all()}
        if set(allocations) != set(categories):
            raise ValueError("Category list changed. Reload setup and try again.")
        for category_id, category in categories.items():
            amount = allocations[category_id]
            budget = session.scalar(select(CategoryBudget).where(
                CategoryBudget.category_id == category_id))
            if budget is None:
                budget = CategoryBudget(category_id=category_id, allocation_cents=amount,
                                        active=amount > 0)
                session.add(budget)
            else:
                budget.allocation_cents = amount
                budget.active = amount > 0
        row.opening_unallocated_cents = opening_unallocated_cents
        preview = _setup_preview_in_session(session, opening_unallocated_cents, start_date,
                                             opening_unallocated_cents == 0)
        row.anchor_date = start_date
        row.tracking_start_date = start_date
        row.activation_include_history = preview["history_included"]
        if start_date == today:
            row.budget_status = "active"
            row.opening_unallocated_cents = preview["starting_funding_cents"]
            _ensure_period(session, start_date)
        else:
            row.budget_status = "scheduled"
    return get_budget_settings()


def get_budget_history(category_id: int | None = None,
                       today: date | None = None) -> list[dict]:
    settings = get_budget_settings()
    today = today or _local_today(settings)
    if today < settings["tracking_start_date"]:
        return []
    periods = ensure_periods_initialized(today)
    history = []
    for period in periods:
        summary = get_period_summary(period)
        if category_id is None:
            history.append(summary)
        else:
            history.extend(item for item in summary["categories"] if item["category_id"] == category_id)
    return history


def get_opening_unallocated_balance() -> int:
    """Return the configured opening funding balance in integer cents."""
    return get_budget_settings()["opening_unallocated_cents"]


def _funding_period(period: date | dict | int | None) -> tuple[date, BudgetPeriod]:
    settings = get_budget_settings()
    if period is None:
        start = get_current_period()["start_date"]
    else:
        start = _resolve_period_start(period)
    if start < settings["tracking_start_date"] or (start - settings["anchor_date"]).days % PERIOD_DAYS:
        raise ValueError("Date is not a tracked period start")
    if start > _period_start(_local_today(settings), settings):
        raise ValueError("Future budget periods are not initialized")
    ensure_periods_initialized(as_of=start + timedelta(days=PERIOD_DAYS - 1))
    with SessionLocal() as session:
        row = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == start))
    if row is None:
        raise ValueError("Budget period has not been initialized")
    return start, row


def get_period_income(period: date | dict | int | None = None) -> int:
    """Return income recorded within one tracked pay period."""
    _, row = _funding_period(period)
    with SessionLocal() as session:
        return session.scalar(select(func.coalesce(func.sum(Transaction.amount_cents), 0)).where(
            Transaction.type == "income", Transaction.date >= row.start_date,
            Transaction.date < row.end_date)) or 0


def get_total_new_category_allocations(period: date | dict | int | None = None) -> int:
    """Return this period's saved base allocations (rollover is not a new allocation)."""
    _, row = _funding_period(period)
    with SessionLocal() as session:
        return session.scalar(select(func.coalesce(func.sum(BudgetAllocation.allocation_cents), 0)).where(
            BudgetAllocation.period_id == row.id)) or 0


def get_unbudgeted_expenses(period: date | dict | int | None = None) -> int:
    """Return expenses whose category had no allocation snapshot in this period."""
    _, row = _funding_period(period)
    with SessionLocal() as session:
        enrolled = select(BudgetAllocation.id).join(BudgetPeriod).where(
            BudgetAllocation.category_id == Transaction.category_id,
            BudgetPeriod.start_date <= row.start_date).exists()
        amount = session.scalar(select(func.coalesce(func.sum(Transaction.amount_cents), 0))
            .where(Transaction.type == "expense", Transaction.date >= row.start_date,
                   Transaction.date < row.end_date, ~enrolled))
        return amount or 0


def _funding_history_through(period: date | dict | int | None = None) -> list[dict]:
    settings = get_budget_settings()
    target_start, target = _funding_period(period)
    with SessionLocal() as session:
        periods = session.scalars(select(BudgetPeriod).where(
            BudgetPeriod.start_date >= settings["tracking_start_date"],
            BudgetPeriod.start_date <= target_start).order_by(BudgetPeriod.start_date)).all()
        income_rows = session.execute(select(BudgetPeriod.id,
            func.coalesce(func.sum(Transaction.amount_cents), 0))
            .join(Transaction, and_(Transaction.type == "income",
                Transaction.date >= BudgetPeriod.start_date,
                Transaction.date < BudgetPeriod.end_date))
            .where(BudgetPeriod.start_date <= target.start_date)
            .group_by(BudgetPeriod.id)).all()
        allocation_rows = session.execute(select(BudgetAllocation.period_id,
            func.coalesce(func.sum(BudgetAllocation.allocation_cents), 0))
            .join(BudgetPeriod, BudgetPeriod.id == BudgetAllocation.period_id)
            .where(BudgetPeriod.start_date <= target.start_date)
            .group_by(BudgetAllocation.period_id)).all()
        unbudgeted_by_period = {}
        for row in periods:
            enrolled_ids = set(session.scalars(select(BudgetAllocation.category_id)
                .join(BudgetPeriod).where(BudgetPeriod.start_date <= row.start_date)).all())
            expense_rows = session.execute(select(Transaction.category_id, Transaction.amount_cents)
                .where(Transaction.type == "expense", Transaction.date >= row.start_date,
                       Transaction.date < row.end_date)).all()
            unbudgeted_by_period[row.id] = sum(amount for category_id, amount in expense_rows
                                               if category_id not in enrolled_ids)

    incomes = dict(income_rows)
    allocations_by_period = dict(allocation_rows)

    running = settings["opening_unallocated_cents"]
    history = []
    for row in periods:
        income = incomes.get(row.id, 0)
        allocations = allocations_by_period.get(row.id, 0)
        unbudgeted = unbudgeted_by_period.get(row.id, 0)
        previous = running
        running = previous + income - allocations - unbudgeted
        history.append({"period": _period_dict(row.start_date, row.end_date, row.id),
                        "previous_unallocated_cents": previous,
                        "income_cents": income,
                        "new_category_allocations_cents": allocations,
                        "unbudgeted_expenses_cents": unbudgeted,
                        "unallocated_cents": running,
                        "funding_shortfall_cents": max(0, -running)})
    return history


def get_previous_period_unallocated_balance(period: date | dict | int) -> int:
    """Return the envelope balance entering a period, including opening funds."""
    start, _ = _funding_period(period)
    settings = get_budget_settings()
    previous_start = start - timedelta(days=PERIOD_DAYS)
    if previous_start < settings["tracking_start_date"]:
        return settings["opening_unallocated_cents"]
    history = _funding_history_through(previous_start)
    return history[-1]["unallocated_cents"] if history else settings["opening_unallocated_cents"]


def get_period_unallocated_balance(period: date | dict | int | None = None) -> int:
    """Compute the envelope balance after the selected period's activity."""
    history = _funding_history_through(period)
    return history[-1]["unallocated_cents"] if history else get_opening_unallocated_balance()


def get_current_unallocated_balance(today: date | None = None) -> int:
    return get_period_unallocated_balance(get_current_period(today))


def get_funding_shortfall(period: date | dict | int | None = None) -> int:
    """Return the positive amount by which planned funding exceeds available funding."""
    return max(0, -get_period_unallocated_balance(period))


def get_total_remaining_category_balances(period: date | dict | int | None = None) -> int:
    """Sum category funds still held, including balances in now-inactive categories."""
    _, target = _funding_period(period)
    return sum(_period_remaining_by_category(target.start_date).values())


def get_period_funding_summary(period: date | dict | int | None = None) -> dict:
    """Return the derived envelope ledger and reconciliation for one period."""
    history = _funding_history_through(period)
    if not history:
        raise ValueError("No tracked budget period exists")
    item = history[-1]
    settings = get_budget_settings()
    _, period_row = _funding_period(item["period"])
    with SessionLocal() as session:
        totals = session.execute(select(
            func.coalesce(func.sum(case((Transaction.type == "income", Transaction.amount_cents), else_=0)), 0),
            func.coalesce(func.sum(case((Transaction.type == "expense", Transaction.amount_cents), else_=0)), 0),
        ).where(Transaction.date >= settings["tracking_start_date"],
                Transaction.date < period_row.end_date)).one()
    income_since_start, expenses_since_start = totals
    category_remaining = get_total_remaining_category_balances(item["period"])
    expected_net = settings["opening_unallocated_cents"] + income_since_start - expenses_since_start
    actual_net = item["unallocated_cents"] + category_remaining
    return {**item,
            "opening_unallocated_cents": settings["opening_unallocated_cents"],
            "income_since_tracking_start_cents": income_since_start,
            "expenses_since_tracking_start_cents": expenses_since_start,
            "total_remaining_category_balances_cents": category_remaining,
            "reconciliation_expected_cents": expected_net,
            "reconciliation_actual_cents": actual_net,
            "reconciliation_difference_cents": actual_net - expected_net}


def get_funding_history(today: date | None = None) -> list[dict]:
    settings = get_budget_settings()
    today = today or _local_today(settings)
    if today < settings["tracking_start_date"]:
        return []
    return _funding_history_through(get_current_period(today))


def get_next_period_planned_allocation(period: date | dict | int | None = None) -> dict:
    """Return the next period's saved or currently planned base allocations."""
    _, current = _funding_period(period)
    next_start = current.start_date + timedelta(days=PERIOD_DAYS)
    with SessionLocal() as session:
        existing = session.scalar(select(BudgetPeriod).where(BudgetPeriod.start_date == next_start))
        if existing is not None:
            total = session.scalar(select(func.coalesce(func.sum(BudgetAllocation.allocation_cents), 0)).where(
                BudgetAllocation.period_id == existing.id)) or 0
            source = "saved"
        else:
            total = session.scalar(select(func.coalesce(func.sum(CategoryBudget.allocation_cents), 0)).where(
                CategoryBudget.active.is_(True))) or 0
            source = "planned"
    return {"period": _period_dict(next_start, next_start + timedelta(days=PERIOD_DAYS)),
            "allocation_cents": total, "source": source}
