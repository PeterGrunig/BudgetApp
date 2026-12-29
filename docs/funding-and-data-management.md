# Funding envelope and database administration

Amounts returned by these services are integer cents. The funding service derives balances from transactions and saved period allocation rows; it does not persist calculated balances.

## Income funding envelope

For each tracked 14-day period, the calculation is:

```text
previous unallocated balance
+ income recorded in this period
- category allocation rows saved for this period
- expenses whose category has no allocation row for this period
= unallocated balance after this period
```

The opening balance is configured with `update_budget_settings(opening_unallocated_cents=...)`. It enters the first tracked period and may be negative. A negative unallocated balance is reported as a funding shortfall; it is not an estimate of a bank balance.

An expense is budgeted when its category has historical envelope membership by that period. `BudgetAllocation` rows are period snapshots. Disabling a category saves zero new allocation rows in later periods while preserving its membership, balance, and subsequent spending. Re-enabling starts new allocations in future periods only. Repeated initialization does not add categories to an existing period; use `set_period_allocation()` for an explicit period change. Missed periods are initialized in order when a service query reaches them, with no scheduler.

Corrections to transactions and period allocation overrides automatically change derived current and historical funding results. Category rollover remains derived from all saved allocation snapshots and applicable expenses. `get_period_funding_summary()` includes expected/actual reconciliation totals and a difference that should be zero.

### Funding service interfaces

- `get_opening_unallocated_balance()` returns configured opening cents.
- `get_previous_period_unallocated_balance(period)` returns the envelope entering a period.
- `get_period_income(period=None)` returns income cents for one period.
- `get_total_new_category_allocations(period=None)` sums that period's saved base allocations; rollover is not counted as a new allocation.
- `get_unbudgeted_expenses(period=None)` sums expenses without an allocation snapshot for their category in that period.
- `get_period_unallocated_balance(period=None)` and `get_current_unallocated_balance(today=None)` return derived envelope balances.
- `get_funding_shortfall(period=None)` returns zero or the positive cents shortfall.
- `get_total_remaining_category_balances(period=None)` includes active and inactive categories with historical allocations.
- `get_period_funding_summary(period=None)` returns period inputs, envelope balance, shortfall, category remainder, and reconciliation values.
- `get_funding_history(today=None)` returns chronological per-period envelope details.
- `get_next_period_planned_allocation(period=None)` returns the next period's saved allocation total, if present, or the current active defaults as a plan. It does not create a future period.

`period` accepts the same period start date, period dictionary, or period ID as the existing budget service functions.

## Backup and reset service interfaces

All reset/clear methods hold SQLite's cross-process `BEGIN IMMEDIATE` write reservation while creating the backup and applying the reset. Concurrent financial writes serialize against that reservation. A backup failure aborts the destructive operation, and changes commit together or roll back. The SQLite backup API includes committed WAL contents.

- `backup_database(destination=None)` creates a standalone database snapshot.
- `reset_budget_history_and_configuration()` deletes period snapshots and category default budgets, then resets funding settings from environment/default dates with zero opening funds and inactive status. It preserves transactions, categories, learned preferences, and Telegram deduplication records. Automatic `$100.00` defaults remain disabled after this reset.
- `clear_transactions()` deletes every transaction and its Telegram deduplication record. It preserves categories, learned preferences, budget settings, period allocations, and category defaults. Since balances are derived, funding results recalculate from the now-empty transaction ledger.
- `clear_category_preferences()` deletes learned description/category associations only.
- `factory_reset()` deletes transactions, Telegram deduplication records, learned preferences, period snapshots, category default budgets, and user-created categories. It preserves or recreates only the canonical `Income` and `Uncategorized` system categories, resets their descriptions/colors, resets funding settings/opening funds to inactive setup, and disables automatic test defaults. Later application initialization does not recreate standard user categories or `$100.00` budgets.

These operations are service-only and are not exposed through Telegram. They do not modify `.env`, API keys, Telegram authorization, application source, or other application configuration files.
