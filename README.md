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

The dashboard provides monthly totals and charts, transaction search and editing, category settings, and remembered category preferences. Budgets and recurring transactions are placeholders in this iteration.

Run the automated tests with:

```powershell
uv run pytest -v
```
