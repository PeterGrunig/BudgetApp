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
uv run uvicorn app.web.server:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The server is bound to localhost so it is not directly exposed to the network. For private Raspberry Pi access, install and sign in to Tailscale on the Pi and your client device, then run `tailscale serve http://127.0.0.1:8000`. Serve provides private tailnet HTTPS access to the local application. Do not use Tailscale Funnel or publish the service publicly. The dashboard checks request origins and accepts forwarded HTTPS only from a loopback proxy.

The dashboard provides monthly totals and charts, transaction search and editing, a dedicated Categories page for category details and remembered preferences, and Settings for backups, data management, and system status. The biweekly budget engine supports rollover, category envelopes, an income-funded unallocated envelope, setup previews, and Telegram budget summaries. Recurring transactions are not implemented.

## Budget setup

Open **Budgets**, enter additional starting funds, set a biweekly allotment for each category, and choose the first payday. Click **Start Budgeting** once; there is no separate save step. Positive allotments automatically receive money, while zero means no new allotment. Starting today funds the first pay period immediately. A future date saves the plan without funding categories early; the first budget service access on or after that date initializes the period. The next payday is exactly 14 days later.

Income recorded through Telegram on the first payday is added automatically. Enter starting funds separately from that recorded income. Earlier income and expenses are included only when starting funds are zero by default; nonzero starting funds are treated as already including earlier history. The page shows the planned allotment and projected unallocated money from the current form values. Editing biweekly allotments changes future periods and preserves current and past balances. A current-period adjustment transfers only the difference from or to unallocated money. See [the budgeting service guide](docs/biweekly-budgeting.md) for detailed calculations and interfaces.

Use **Settings → Data Management → Reset Budgets** to keep transactions and categories while clearing budget history and returning to setup. **Factory Reset** additionally removes transactions, user categories, and remembered AI preferences; it requires typing `RESET`. Both operations create a backup first. Downloaded and automatic backups are saved next to the database under `data/`, with names such as `budget.backup-<timestamp>.sqlite3` and `budget.before-factory-reset-<timestamp>.sqlite3`.

Deleting a category with transactions or budget history archives it and preserves its financial records. Categories without financial history are removed. Archived categories can be restored from Categories.

Create a consistent database backup manually, or from a systemd timer, with:

```powershell
uv run python scripts/backup_database.py
```

The command prints the created backup path. Backups are stored next to the database under `data/`, with names such as `budget.backup-<timestamp>.sqlite3`. Existing backups are retained; the command does not delete old files.

Settings also has a **Database backups** section showing creation time, size, and reason, with a download action for each backup. **Create Backup Now** writes a timestamped backup. **Create and download backup** creates one and returns it in the browser. The backup files remain under `data/` beside `budget.db`; keep a copy on another device or drive for SD card recovery.

Restoration is deliberately offline because Telegram and the dashboard are separate processes that can hold SQLite connections. Stop both services before restoring. Copy the desired `.sqlite3` file onto the Pi, then run:

```sh
uv run python scripts/restore_database.py data/budget.backup-<timestamp>.sqlite3
```

The command validates the SQLite file and application schema, runs integrity and foreign-key checks, displays a preview of its transaction/category counts, budget status, and latest transaction date, and asks you to type `RESTORE`. It first makes a safety copy of the current database. If restoration or verification fails, it attempts to restore that safety copy. Application configuration and `.env` secrets are not part of the database restore. Restart the Telegram bot and dashboard after a successful restore.

After a Raspberry Pi SD card failure, replace the card and reinstall the OS, clone the repository, restore the separately stored `.env` securely, and run `uv sync`. Copy a known-good database backup to the Pi, then use the restore command above before starting either application. Do not run database initialization first; restoration supplies the database. Keep the backup copy on separate storage so the SD card failure does not also destroy it.

The lightweight `GET /health` endpoint reports that the web process is responding. `GET /ready` runs a read-only database connectivity query and returns HTTP 503 if the database is unavailable. Settings shows database status, Telegram heartbeat freshness, the timestamp of the latest successful backup, and process uptime. Telegram heartbeats are local status data and do not make OpenAI requests. Archived categories can be restored from the Categories page.

Run the automated tests with:

```powershell
uv run pytest -v
```

Tests use isolated temporary SQLite databases with foreign keys enabled. The reset-lock test uses Python's multiprocessing `spawn` context, including on Linux. For focused debugging, run one file with `uv run pytest -v tests/test_budgets.py` or one test with its full `tests/test_file.py::test_name` selector. No test uses the real `data/budget.db`.

The suite also verifies restoring a realistic backup to a separate SQLite file with `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. Browser workflows currently use FastAPI's test client, which exercises real HTTP form submissions but is not a browser automation suite. Playwright and browser binaries are not installed; no browser dependencies are included in production requirements.

Known noncritical issue: the Telegram heartbeat is not reliable in the current deployment. Telegram messaging itself works; Settings may show its heartbeat as stale or missing. This does not block financial entry or budget calculations.

Online database restoration and file upload are intentionally not available. The offline command is the supported restore workflow and requires both application processes to be stopped.

The active Budgets page uses the existing idempotent budget service to materialize any missed pay-period snapshots after a payday. GET routes do not create, edit, or delete transactions, categories, or user configuration; explicit changes and data-management operations use POST with CSRF validation.
