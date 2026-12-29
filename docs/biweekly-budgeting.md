# Biweekly budget service

`app.services.budgets` is independent of Telegram, OpenAI, and FastAPI. Amounts are integer cents. Period starts are inclusive and ends are exclusive.

## Setup and activation

Set these optional environment values to choose the initial payday schedule and local timezone:

```env
BUDGET_ANCHOR_DATE=2027-01-01
BUDGET_TRACKING_START_DATE=2027-01-01
BUDGET_TIMEZONE=America/Denver
```

Budgeting starts `inactive`. Startup and settings reads do not create category budgets or pay periods. Configure default category amounts with `set_category_budget()` and opening funding with `update_budget_settings()`. `get_setup_preview()` shows opening funds, pre-activation income and expenses, the history inclusion decision, first allocation total, and expected remaining unallocated funds. It includes income and unbudgeted expenses dated on the activation day in `projected_unallocated_cents`. Same-day income stays in the first period ledger instead of being copied into opening funds, avoiding double counting.

By default, pre-activation history is included only when opening funding is zero. A nonzero opening balance is treated as already including the earlier transaction history. Pass `include_pre_activation_history=True` or `False` to the preview and activation functions to choose explicitly. On activation, included historical net activity is folded into the opening funding value; the transaction history is unchanged, and transactions dated before tracking start are excluded from budget-period calculations.

`activate_budgeting()` starts today in the configured timezone. `schedule_budget_activation(start_date)` schedules a future payday. A scheduled budget creates no periods before its selected date. The first active service call on or after that date initializes the period; there is no background scheduler. Activation is atomic and idempotent. Resetting budgets or factory-resetting returns the lifecycle to inactive setup.

`initialize_budget_configuration(seed_defaults=True)` is the explicit development/test seeding path. Normal startup and reads never generate `$100` allocations.

The dashboard setup form posts all category amounts, starting unallocated funds, and the first payday together to `start_budgeting_with_configuration(start_date, allocations, opening_unallocated_cents)`. The service validates the full category set and saves the setup in one transaction. A positive amount automatically activates that category's future allotment; zero disables future allotments while leaving any saved period allocation and accumulated rollover intact. When the payday is today, the service initializes the first period in the same transaction, so the category allotments are funded immediately. For a future payday, it saves the setup without creating a period. Repeated start requests are rejected once the budget is active or scheduled.

The browser preview recalculates the total biweekly allotment and projected unallocated money from the values currently in the form. The server independently validates the submitted amounts. Income recorded on the selected current payday is automatically included. Starting funds should be entered separately from recorded income. Earlier transaction history remains governed by the existing rule: zero starting funds includes history; a nonzero starting balance assumes earlier transactions are already reflected.

Editing normal biweekly allotments changes only future periods. A current-period adjustment changes the saved allocation by the difference between the old and new amount; the funding ledger correspondingly transfers that difference from or to unallocated money. It does not add a second copy of the full allocation.

## Service interfaces

- `get_budget_status()` returns the lifecycle state and configured start date.
- `get_setup_preview(include_pre_activation_history=None)` returns funding and first-period allocation preview values.
- `activate_budgeting(start_date=None, include_pre_activation_history=None)` activates today; `schedule_budget_activation(start_date, ...)` schedules a future start.
- `get_local_today()` returns the current date in the configured budget timezone.
- `get_budget_settings()` and `update_budget_settings(anchor_date=None, tracking_start_date=None, timezone_name=None, opening_unallocated_cents=None)` read and edit setup values.
- `get_period_for_date(day)`, `get_current_period(today=None)`, `get_previous_period(period)`, and `get_next_period(period)` return period dictionaries with `id`, `start_date`, and `end_date`.
- `get_category_budgets()` returns configured category IDs, names, allocation cents, and active state. `set_category_budget(category_id, allocation_cents, active=True)` changes future defaults.
- `ensure_periods_initialized(as_of=None)` snapshots eligible periods in order and can be called repeatedly.
- `get_period_allocation(period, category_id)` reads a saved snapshot. `set_period_allocation(period_start, category_id, allocation_cents)` sets a specific period override.
- `get_category_spending(category_id, period)`, `get_category_rollover(category_id, period)`, and `get_category_remaining(category_id, period)` calculate category envelope balances from transaction history.
- `get_period_summary(period=None)` returns each enrolled category's base allocation, rollover, available, spent, remaining, and over-budget status. Categories stay enrolled after their recurring allocation is disabled; their balance and spending remain visible.
- `get_unbudgeted_category_spending(period)` returns per-category expense totals for categories without envelope membership in that period.
- `get_budget_history(category_id=None, today=None)` returns chronological period summaries.
- `get_period_unallocated_balance(period=None)`, `get_total_remaining_category_balances(period=None)`, and `get_period_funding_summary(period=None)` provide envelope, aggregate category, and reconciliation totals. Aggregate category balances reuse the same calculation as individual category balances.
- `get_next_period_planned_allocation(period=None)` returns saved or currently configured next-period allocations without creating a future period.

Historical transaction edits, reassignment, deletion, and allocation overrides recalculate the derived current and historical balances. The expected reconciliation is `opening funding + recorded income - recorded expenses`; unbudgeted expenses reduce the unallocated envelope.
