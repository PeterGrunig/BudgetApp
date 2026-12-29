# BudgetApp

A personal budgeting app with a Telegram transaction bot and a local web dashboard. Both applications use the same SQLite database at `data/budget.db`.

## Setup

Install [uv](https://docs.astral.sh/uv/) and sync the project dependencies:

```powershell
uv sync
```

Create a `.env` file in the project root for the Telegram bot and natural-language transaction parsing:

```env
TELEGRAM_BOT_TOKEN=your-telegram-bot-token
TELEGRAM_USER_ID=your-telegram-user-id
OPENAI_API_KEY=your-openai-api-key
OPENAI_MODEL=your-configured-model
```

Initialize the database and default categories:

```powershell
uv run python init_db.py
```

## Run the applications

Start the Telegram bot:

```powershell
uv run python main.py
```

Start the dashboard in a separate terminal:

```powershell
uv run uvicorn app.web.server:app --reload
```

Open `http://127.0.0.1:8000`. Uvicorn binds to localhost by default, and the dashboard is intended for local use. Remote access and deployment security must be configured before Raspberry Pi deployment; do not expose this development server directly to the internet.

The dashboard provides monthly totals and charts, transaction search and editing, category settings, and remembered category preferences. The biweekly budget engine supports rollover, category envelopes, an income-funded unallocated envelope, setup previews, and Telegram budget summaries. Recurring transactions are not implemented.

## Budget setup

Budgeting remains inactive until explicitly activated. Configure optional `BUDGET_ANCHOR_DATE`, `BUDGET_TRACKING_START_DATE`, and `BUDGET_TIMEZONE` values, set category defaults and opening funds through the budget service, review `get_setup_preview()`, then call `activate_budgeting()` or `schedule_budget_activation(date)` from an application setup tool. Normal startup does not create test allocations or budget periods. See [the budgeting service guide](docs/biweekly-budgeting.md) for the funding policy and service interfaces.

Deleting a category with transactions or budget history archives it and preserves its financial records. Categories without financial history are removed. Archived categories can be restored from Settings.

Run the automated tests with:

```powershell
uv run pytest -v
```
