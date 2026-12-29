# Biweekly budget service

`app.services.budgets` is independent of Telegram, OpenAI, and FastAPI. It stores all amounts as integer cents and calculates spending from transaction dates with inclusive period starts and exclusive period ends.

## Configure before production use

The application currently seeds test values. Set these variables in `.env` before relying on budget balances:

```env
BUDGET_ANCHOR_DATE=2027-01-01
BUDGET_TRACKING_START_DATE=2027-01-01
BUDGET_TIMEZONE=America/Denver
```

Replace the anchor with an actual payday before the first budget period is created. The tracking start must be on the same 14-day schedule. The first tracked period starts with zero rollover; earlier transactions are excluded from rollover calculations. Settings persist after initialization. Anchor and tracking dates cannot be changed once periods exist. A backup is made before the initial budget table migration.

## Service interfaces

- `initialize_budget_configuration()` inserts singleton settings and $100.00 active defaults for existing non-Income categories. Existing values are retained.
- `get_budget_settings()` and `update_budget_settings(anchor_date=None, tracking_start_date=None, timezone_name=None)` read or edit configuration.
- `get_period_for_date(day)`, `get_current_period(today=None)`, `get_previous_period(period)`, and `get_next_period(period)` return period dictionaries with `id`, `start_date`, and `end_date`. Date arguments can be period start dates; navigation does not create future periods.
- `get_category_budgets()` returns category IDs, names, allocation cents, and active state. `set_category_budget(category_id, allocation_cents, active=True)` changes the default for future uninitialized periods.
- `ensure_periods_initialized(as_of=None)` snapshots missing periods chronologically through the period containing the given date (or configured local today). It is safe to call repeatedly.
- `get_period_allocation(period, category_id)` reads a saved snapshot. `set_period_allocation(period_start, category_id, allocation_cents)` sets an explicit period override.
- `get_category_spending(category_id, period)`, `get_category_rollover(category_id, period)`, and `get_category_remaining(category_id, period)` calculate balances from current expense transactions.
- `get_period_summary(period=None)` returns period dates and per-category `base_allocation_cents`, `rollover_cents`, `available_cents`, `spending_cents`, `remaining_cents`, and `over_budget`.
- `get_budget_history(category_id=None)` returns chronological summaries through the current period.

Periods are never pre-created beyond an explicit override. Changes or deletions to transactions automatically affect calculated spending and all later rollover balances.
