import secrets
import logging
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.services import categories as category_service
from app.services import category_preferences as preference_service
from app.services import transactions as transaction_service
from app.services import budgets as budget_service
from app.services import data_management as data_service
from app.services import database_restore as restore_service
from app.services import health as health_service

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/health")
def health_check():
    return {"status": "ok"}


@router.get("/ready")
def readiness_check():
    if health_service.database_ready():
        return {"status": "ready"}
    return JSONResponse({"status": "unavailable"}, status_code=503)


def csrf_valid(request: Request, csrf_token: str = Form("")) -> None:
    cookie = request.cookies.get("budget_csrf", "")
    if not cookie or not secrets.compare_digest(cookie, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        host = urlsplit("//" + request.headers.get("host", ""))
        expected_scheme = request.url.scheme
        peer = request.client.host if request.client else ""
        if peer in {"127.0.0.1", "::1", "localhost"}:
            forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
            if forwarded in {"http", "https"}:
                expected_scheme = forwarded
        try:
            origin_port = parsed.port or (443 if parsed.scheme == "https" else 80)
            host_port = host.port or (443 if expected_scheme == "https" else 80)
            same_host = (parsed.hostname is not None and host.hostname is not None
                         and parsed.hostname.casefold() == host.hostname.casefold()
                         and origin_port == host_port)
        except ValueError:
            same_host = False
        if (parsed.scheme not in {"http", "https"} or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment or not same_host
                or parsed.scheme != expected_scheme):
            raise HTTPException(status_code=403, detail="Invalid request origin")


@router.get("/budgets", response_class=HTMLResponse)
def budgets_page(request: Request, period: str | None = None, history_category_id: int | None = None,
                 notice: str | None = None):
    status = budget_service.get_budget_status()
    today = budget_service.get_local_today()
    if status["status"] == "scheduled" and today >= status["start_date"]:
        budget_service.ensure_periods_initialized(today)
        status = budget_service.get_budget_status()
    settings = budget_service.get_budget_settings()
    configurations = budget_service.get_expense_budget_configurations()
    preview_date = status["start_date"] if status["status"] == "scheduled" else today
    include_history = settings["activation_include_history"] if status["status"] == "scheduled" else None
    preview = budget_service.get_setup_preview(include_history, activation_date=preview_date)
    context = {"page": "budgets", "status": status, "today": today,
               "settings": settings, "configurations": configurations,
               "preview": preview, "notice": notice, "timedelta": timedelta,
               "tomorrow": today + timedelta(days=1),
               "setup_values": {"first_payday": today.isoformat(),
                   "opening_unallocated": f"{settings['opening_unallocated_cents'] / 100:.2f}",
                   "allocations": {item["category_id"]: f"{item['allocation_cents'] / 100:.2f}"
                                   for item in configurations}}}
    if status["status"] != "active":
        return render(request, "budgets.html", **context)

    budget_service.ensure_periods_initialized(today)
    current = budget_service.get_current_period(today)
    current_start = current["start_date"]
    requested_start = current_start
    if period:
        if period == "next":
            requested_start = current_start + timedelta(days=14)
        else:
            try:
                requested_start = date.fromisoformat(period)
            except ValueError as exc:
                raise HTTPException(400, "Invalid pay period date") from exc
    if (requested_start - settings["anchor_date"]).days % 14 or requested_start < settings["tracking_start_date"]:
        raise HTTPException(400, "Pay period does not match the configured payday schedule")
    if requested_start > current_start + timedelta(days=14):
        raise HTTPException(400, "Only the next pay period can be previewed")
    context["current_period"] = current
    context["next_plan"] = budget_service.get_next_period_planned_allocation(current)
    context["selected_period_start"] = requested_start
    context["previous_period_start"] = (requested_start - timedelta(days=14)
        if requested_start > settings["tracking_start_date"] else None)
    context["next_period_query"] = ("next" if requested_start == current_start else
        (requested_start + timedelta(days=14)).isoformat() if requested_start < current_start else None)
    context["period_kind"] = "future" if requested_start > current_start else (
        "current" if requested_start == current_start else "historical")
    context["funding_history"] = budget_service.get_funding_history(today=today)
    if requested_start > current_start:
        # Preview only. The service reports planned total without creating a period.
        context["future_plan"] = budget_service.get_next_period_planned_allocation(current)
        context["summary"] = None
        context["funding"] = None
        context["unbudgeted"] = []
    else:
        context["summary"] = budget_service.get_period_summary(requested_start)
        context["period_allocations"] = {item["category_id"]: item["base_allocation_cents"]
                                          for item in context["summary"]["categories"]}
        context["funding"] = budget_service.get_period_funding_summary(requested_start)
        context["unbudgeted"] = budget_service.get_unbudgeted_category_spending(requested_start)
        context["history_category_id"] = history_category_id
        context["category_history"] = (budget_service.get_budget_history(
            category_id=history_category_id, today=today) if history_category_id else [])
    selected_end = requested_start + timedelta(days=14)
    context["period_end_exclusive"] = selected_end
    context["days_remaining"] = max(0, (current["end_date"] - today).days)
    context["period_progress"] = min(100, max(0, (today - current_start).days * 100 // 14))
    context["next_payday"] = current["end_date"]
    return render(request, "budgets.html", **context)


@router.post("/budgets/start", dependencies=[Depends(csrf_valid)])
async def start_budgeting_from_setup(request: Request):
    if budget_service.get_budget_status()["status"] != "inactive":
        raise HTTPException(409, "Budgeting has already been started or scheduled")
    form = await request.form()
    configurations = budget_service.get_expense_budget_configurations()
    values = _raw_setup_values(form, configurations)
    try:
        start_date, opening_cents, allocations = _parse_setup_values(values)
        budget_service.start_budgeting_with_configuration(
            start_date, allocations, opening_unallocated_cents=opening_cents)
    except (ValueError, TypeError) as exc:
        return _render_setup_error(request, values, str(exc), status_code=400)
    notice = "budgeting-started" if start_date == budget_service.get_local_today() else "budgeting-scheduled"
    return RedirectResponse(f"/budgets?notice={notice}", status_code=303)


@router.post("/budgets/confirm", dependencies=[Depends(csrf_valid)])
async def confirm_budget_setup(request: Request):
    if budget_service.get_budget_status()["status"] != "inactive":
        raise HTTPException(409, "Budget setup is no longer active")
    form = await request.form()
    configurations = budget_service.get_expense_budget_configurations()
    values = _raw_setup_values(form, configurations)
    try:
        start_date, opening_cents, allocations = _parse_setup_values(values)
        preview = budget_service.preview_budget_setup(start_date, allocations, opening_cents)
    except (ValueError, TypeError) as exc:
        return _render_setup_error(request, values, str(exc), status_code=400)
    return _render_setup_confirmation(request, values, preview)


@router.post("/budgets/defaults", dependencies=[Depends(csrf_valid)])
async def update_budget_defaults(request: Request):
    if budget_service.get_budget_status()["status"] != "active":
        raise HTTPException(409, "Use initial setup to change budget defaults")
    form = await request.form()
    updates = []
    for config in budget_service.get_expense_budget_configurations():
        try:
            cents = _allocation_cents(
                str(form.get(f"allocation_{config['category_id']}", "0")).strip() or "0")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        updates.append((config["category_id"], cents, cents > 0))
    for category_id, cents, active in updates:
        budget_service.set_category_budget(category_id, cents, active=active)
    return RedirectResponse("/budgets?notice=defaults-saved", status_code=303)


@router.post("/budgets/period-allocation", dependencies=[Depends(csrf_valid)])
def update_period_allocation(period_start: date = Form(...), category_id: int = Form(...),
                             allocation: str = Form(...), csrf_token: str = Form(...)):
    current = budget_service.get_current_period()
    if period_start > current["start_date"]:
        raise HTTPException(400, "Future period previews are read-only")
    try:
        budget_service.set_period_allocation(period_start, category_id, _allocation_cents(allocation))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return RedirectResponse(f"/budgets?period={period_start.isoformat()}&notice=period-allocation-saved", status_code=303)


@router.post("/settings/data/export", dependencies=[Depends(csrf_valid)])
def export_database(request: Request):
    _require_local_admin(request)
    try:
        path = data_service.backup_database(bind=data_service.engine)
    except Exception as exc:
        raise HTTPException(500, "Database backup failed") from exc
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=Path(path).name,
                        background=None)


@router.post("/settings/data/backups/create", dependencies=[Depends(csrf_valid)])
def create_database_backup(request: Request):
    _require_local_admin(request)
    try:
        data_service.backup_database(bind=data_service.engine)
    except Exception as exc:
        logger.error("Manual database backup failed: error_type=%s", type(exc).__name__)
        return RedirectResponse("/settings?notice=backup-failed", status_code=303)
    return RedirectResponse("/settings?notice=backup-created", status_code=303)


@router.get("/settings/data/backups/{backup_name}/download")
def download_database_backup(backup_name: str, request: Request):
    _require_local_admin(request)
    try:
        path = restore_service.resolve_backup_name(
            backup_name, database_path=data_service.engine.url.database)
    except ValueError as exc:
        raise HTTPException(404, "Backup not found") from exc
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=path.name)


@router.post("/settings/data/{operation}", dependencies=[Depends(csrf_valid)])
def data_management_action(operation: str, request: Request, confirmation: str = Form("")):
    _require_local_admin(request)
    actions = {"reset-budgets": lambda: data_service.reset_budget_history_and_configuration(bind=data_service.engine),
               "clear-transactions": lambda: data_service.clear_transactions(bind=data_service.engine),
               "clear-preferences": lambda: data_service.clear_category_preferences(bind=data_service.engine),
               "factory-reset": lambda: data_service.factory_reset(bind=data_service.engine)}
    if operation not in actions:
        raise HTTPException(404, "Unknown data-management operation")
    if operation == "factory-reset" and confirmation != "RESET":
        raise HTTPException(400, "Type RESET to confirm the factory reset")
    if operation != "factory-reset" and confirmation != "yes":
        raise HTTPException(400, "Confirm this data-management operation")
    try:
        actions[operation]()
    except Exception as exc:
        logger.error("Data management operation failed: operation=%s error_type=%s",
                     operation, type(exc).__name__)
        return RedirectResponse(f"/settings?notice={operation}-failed", status_code=303)
    if operation == "factory-reset":
        return RedirectResponse("/budgets?notice=factory-reset-complete", status_code=303)
    return RedirectResponse(f"/settings?notice={operation}-complete", status_code=303)


def _require_local_admin(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(403, "Data management is available only from localhost")


@router.get("/recurring", response_class=HTMLResponse)
def recurring_placeholder(request: Request):
    return render(request, "placeholder.html", page="recurring", heading="Recurring transactions")


def templates(request: Request):
    return request.app.state.templates


def render(request: Request, template: str, **context):
    return templates(request).TemplateResponse(request=request, name=template,
        context={"csrf_token": request.state.csrf_token, **context})


def _raw_setup_values(form, configurations: list[dict]) -> dict:
    return {"first_payday": str(form.get("first_payday", "")),
            "opening_unallocated": str(form.get("opening_unallocated", "0")),
            "allocations": {item["category_id"]: (str(form.get(f"allocation_{item['category_id']}"))
                if form.get(f"allocation_{item['category_id']}") is not None else None)
                for item in configurations}}


def _parse_setup_values(values: dict) -> tuple[date, int, dict[int, int]]:
    start_date = date.fromisoformat(values["first_payday"])
    today = budget_service.get_local_today()
    if start_date < today:
        raise ValueError("First payday cannot be in the past")
    opening_cents = _allocation_cents(values["opening_unallocated"].strip() or "0")
    configurations = budget_service.get_expense_budget_configurations()
    allocations = {}
    for item in configurations:
        raw = values["allocations"].get(item["category_id"])
        if raw is None:
            raise ValueError(f"Missing allotment for {item['category_name']}; reload setup and try again")
        allocations[item["category_id"]] = _allocation_cents(raw.strip() or "0")
    return start_date, opening_cents, allocations


def _setup_template_context(request: Request, values: dict) -> dict:
    status = budget_service.get_budget_status()
    today = budget_service.get_local_today()
    settings = budget_service.get_budget_settings()
    configurations = budget_service.get_expense_budget_configurations()
    preview = budget_service.get_setup_preview(activation_date=today)
    return {"page": "budgets", "status": status, "today": today, "settings": settings,
            "configurations": configurations, "preview": preview, "notice": None,
            "timedelta": timedelta, "tomorrow": today + timedelta(days=1),
            "setup_values": values}


def _render_setup_confirmation(request: Request, values: dict, preview: dict):
    context = _setup_template_context(request, values)
    context["confirmation_preview"] = preview
    context["confirmation_date"] = date.fromisoformat(values["first_payday"])
    return render(request, "budgets.html", **context)


def _render_setup_error(request: Request, values: dict, message: str, status_code: int):
    context = _setup_template_context(request, values)
    context["setup_error"] = message
    response = render(request, "budgets.html", **context)
    response.status_code = status_code
    return response


def selected_month(year: int | None, month: int | None) -> tuple[int, int]:
    today = date.today()
    year = year or today.year
    month = month or today.month
    if not 1 <= month <= 12 or not 2000 <= year <= 2100:
        raise HTTPException(status_code=400, detail="Invalid month or year")
    return year, month


def amount_cents(value: str) -> int:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Enter a valid amount") from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
        raise ValueError("Amount must be positive with no more than two decimal places")
    return int(amount * 100)


def _allocation_cents(value: str) -> int:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Enter an allocation with up to two decimal places") from exc
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ValueError("Allocation must be zero or greater with up to two decimal places")
    return int(amount * 100)


def _signed_cents(value: str) -> int:
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Enter a valid opening balance") from exc
    if not amount.is_finite() or amount.as_tuple().exponent < -2:
        raise ValueError("Opening balance must have up to two decimal places")
    return int(amount * 100)


@router.get("/", response_class=HTMLResponse)
def overview(request: Request, year: int | None = None, month: int | None = None):
    year, month = selected_month(year, month)
    summary = transaction_service.get_monthly_summary(year, month)
    previous_year, previous_month = ((year - 1, 12) if month == 1 else (year, month - 1))
    next_year, next_month = ((year + 1, 1) if month == 12 else (year, month + 1))
    return render(request, "overview.html", page="overview", year=year, month=month,
                  summary=summary, today=date.today().isoformat(), previous_year=previous_year,
                  previous_month=previous_month, next_year=next_year, next_month=next_month)


@router.get("/transactions", response_class=HTMLResponse)
def transactions_page(request: Request, year: int | None = None, month: int | None = None,
                      category_id: str | None = None, transaction_type: str | None = None,
                      search: str = "", partial: bool = False, day: int | None = None,
                      start_date: date | None = None, end_date: date | None = None):
    if start_date is None and end_date is None:
        year, month = selected_month(year, month)
    else:
        year, month = year or date.today().year, month or date.today().month
    try:
        selected_category = int(category_id) if category_id else None
    except ValueError as exc:
        raise HTTPException(400, "Invalid category") from exc
    rows = transaction_service.list_transactions(
        None if start_date or end_date else year,
        None if start_date or end_date else month, selected_category, transaction_type, search,
        start_date=start_date, end_date=end_date)
    if day is not None:
        try:
            selected_date = date(year, month, day).isoformat()
        except ValueError as exc:
            raise HTTPException(400, "Invalid day") from exc
        rows = [row for row in rows if row["date"] == selected_date]
    is_htmx = request.headers.get("HX-Request", "").casefold() == "true"
    template = "partials/transaction_rows.html" if partial or is_htmx else "transactions.html"
    return render(request, template, page="transactions", rows=rows,
                  categories=category_service.get_categories(), year=year, month=month,
                  category_id=selected_category, transaction_type=transaction_type, search=search,
                  today=date.today().isoformat())


@router.post("/transactions", dependencies=[Depends(csrf_valid)])
def create_transaction(request: Request, description: str = Form(...), amount: str = Form(...),
                       category_id: int = Form(...), transaction_date: date = Form(...),
                       transaction_type: str = Form(...)):
    try:
        cents = amount_cents(amount)
        if transaction_type not in {"income", "expense"} or not description.strip() or len(description.strip()) > 255:
            raise ValueError("Check the transaction details")
        transaction_service.add_transaction(cents, description.strip(), category_id,
                                            transaction_date, transaction_type)
    except (ValueError, SQLAlchemyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) if isinstance(exc, ValueError)
                            else "Could not save transaction") from exc
    return RedirectResponse("/transactions", status_code=303)


@router.post("/transactions/{transaction_id}/edit", dependencies=[Depends(csrf_valid)])
def edit_transaction(transaction_id: int, request: Request, description: str = Form(...),
                     amount: str = Form(...), category_id: int = Form(...),
                     transaction_date: date = Form(...), transaction_type: str = Form(...),
                     remember: bool = Form(False)):
    current = transaction_service.get_transaction(transaction_id)
    if current is None:
        raise HTTPException(404, "Transaction not found")
    try:
        cents = amount_cents(amount)
        if transaction_type not in {"income", "expense"} or not description.strip():
            raise ValueError("Check the transaction details")
        transaction_service.update_transaction(transaction_id, cents, description.strip(), category_id,
                                               transaction_date, transaction_type)
        if remember and category_id != current["category_id"]:
            preference_service.set_category_preference(description, category_id)
    except (ValueError, SQLAlchemyError) as exc:
        raise HTTPException(400, "Could not update transaction: " +
                            (str(exc) if isinstance(exc, ValueError) else "database error")) from exc
    return RedirectResponse("/transactions", status_code=303)


@router.post("/transactions/{transaction_id}/delete", dependencies=[Depends(csrf_valid)])
def remove_transaction(transaction_id: int):
    if not transaction_service.delete_transaction(transaction_id):
        raise HTTPException(404, "Transaction not found")
    return RedirectResponse("/transactions", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, notice: str | None = None):
    try:
        latest = data_service.get_latest_backup(bind=data_service.engine)
        latest_backup = latest[1].isoformat(timespec="seconds") if latest else None
    except OSError as exc:
        logger.warning("Could not inspect database backup status: error_type=%s", type(exc).__name__)
        latest_backup = None
    heartbeat = health_service.get_telegram_heartbeat()
    uptime = max(0, int(time.monotonic() - request.app.state.started_at))
    backup_rows = restore_service.list_database_backups(
        database_path=data_service.engine.url.database)
    return render(request, "settings.html", page="settings",
                  notice=notice,
                  dashboard_status="healthy",
                  database_status="healthy" if health_service.database_ready() else "unavailable",
                  telegram_status=heartbeat["status"],
                  telegram_heartbeat=heartbeat["last_heartbeat"],
                  latest_backup=latest_backup, uptime_seconds=uptime, backups=backup_rows)


@router.get("/categories", response_class=HTMLResponse)
def categories_page(request: Request, notice: str | None = None):
    configurations = budget_service.get_expense_budget_configurations()
    allotments = {item["category_id"]: item["allocation_cents"]
                  for item in configurations}
    colors = {item["category_id"]: item["color"] for item in configurations}
    categories = [{**item, "color": colors.get(item["id"], "#64748b")}
                  for item in category_service.get_categories()]
    return render(request, "categories.html", page="categories",
                  categories=categories,
                  archived_categories=category_service.get_archived_categories(),
                  preferences=preference_service.get_category_preferences(),
                  allotments=allotments, notice=notice)


@router.post("/categories", dependencies=[Depends(csrf_valid)])
def create_category(name: str = Form(...), description: str = Form(""), color: str = Form("#64748b")):
    name = name.strip()
    if not name or len(name) > 50 or not _valid_color(color):
        raise HTTPException(400, "Enter a category name and valid color")
    try:
        category_service.add_category(name, description.strip(), color)
    except IntegrityError as exc:
        raise HTTPException(400, "A category with that name already exists") from exc
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/{category_id}/delete", dependencies=[Depends(csrf_valid)])
def remove_category(category_id: int):
    try:
        deleted = category_service.delete_category(category_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(400, "Category could not be deleted") from exc
    if not deleted:
        raise HTTPException(404, "Category not found")
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/{category_id}/restore", dependencies=[Depends(csrf_valid)])
def restore_category(category_id: int):
    if not category_service.restore_category(category_id):
        raise HTTPException(404, "Category not found")
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/preferences", dependencies=[Depends(csrf_valid)])
def create_preference(description: str = Form(...), category_id: int = Form(...)):
    try:
        preference_service.set_category_preference(description, category_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/preferences/{preference_id}", dependencies=[Depends(csrf_valid)])
def update_preference(preference_id: int, category_id: int = Form(...)):
    existing = preference_service.get_category_preferences()
    preference = next((item for item in existing if item["id"] == preference_id), None)
    if preference is None:
        raise HTTPException(404, "Preference not found")
    preference_service.set_category_preference(preference["normalized_description"], category_id)
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/preferences/{preference_id}/delete", dependencies=[Depends(csrf_valid)])
def remove_preference(preference_id: int):
    if not preference_service.delete_category_preference(preference_id):
        raise HTTPException(404, "Preference not found")
    return RedirectResponse("/categories", status_code=303)


@router.post("/categories/{category_id}", dependencies=[Depends(csrf_valid)])
def update_category(category_id: int, name: str = Form(...), description: str = Form(""),
                    color: str = Form("#64748b")):
    name = name.strip()
    if not name or len(name) > 50 or not _valid_color(color):
        raise HTTPException(400, "Enter a category name and valid color")
    try:
        existing = category_service.get_category(category_id)
        if existing is None:
            raise HTTPException(404, "Category not found")
        if existing["name"].casefold() in {"income", "uncategorized"}:
            if name.casefold() != existing["name"].casefold():
                raise ValueError("System categories cannot be renamed")
            category_service.update_category_description(category_id, description)
        elif not category_service.rename_category(category_id, name, description.strip()):
            raise HTTPException(404, "Category not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    category_service.update_category_color(category_id, color)
    return RedirectResponse("/categories", status_code=303)


def _valid_color(value: str) -> bool:
    return len(value) == 7 and value.startswith("#") and all(char in "0123456789abcdefABCDEF" for char in value[1:])
