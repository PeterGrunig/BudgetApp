import secrets
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.services import categories as category_service
from app.services import category_preferences as preference_service
from app.services import transactions as transaction_service

router = APIRouter()


@router.get("/budgets", response_class=HTMLResponse)
def budgets_placeholder(request: Request):
    return render(request, "placeholder.html", page="budgets", heading="Budgets")


@router.get("/recurring", response_class=HTMLResponse)
def recurring_placeholder(request: Request):
    return render(request, "placeholder.html", page="recurring", heading="Recurring transactions")


def csrf_valid(request: Request, csrf_token: str = Form("")) -> None:
    cookie = request.cookies.get("budget_csrf", "")
    if not cookie or not secrets.compare_digest(cookie, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def templates(request: Request):
    return request.app.state.templates


def render(request: Request, template: str, **context):
    return templates(request).TemplateResponse(request=request, name=template,
        context={"csrf_token": request.state.csrf_token, **context})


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
                      search: str = "", partial: bool = False, day: int | None = None):
    year, month = selected_month(year, month)
    try:
        selected_category = int(category_id) if category_id else None
    except ValueError as exc:
        raise HTTPException(400, "Invalid category") from exc
    rows = transaction_service.list_transactions(year, month, selected_category, transaction_type, search)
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
def settings_page(request: Request):
    return render(request, "settings.html", page="settings",
                  categories=category_service.get_categories(),
                  archived_categories=category_service.get_archived_categories(),
                  preferences=preference_service.get_category_preferences())


@router.post("/settings/categories", dependencies=[Depends(csrf_valid)])
def create_category(name: str = Form(...), description: str = Form(""), color: str = Form("#64748b")):
    name = name.strip()
    if not name or len(name) > 50 or not _valid_color(color):
        raise HTTPException(400, "Enter a category name and valid color")
    try:
        category_service.add_category(name, description.strip(), color)
    except IntegrityError as exc:
        raise HTTPException(400, "A category with that name already exists") from exc
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/categories/{category_id}", dependencies=[Depends(csrf_valid)])
def update_category(category_id: int, name: str = Form(...), description: str = Form(""),
                    color: str = Form("#64748b")):
    name = name.strip()
    if not name or len(name) > 50 or not _valid_color(color):
        raise HTTPException(400, "Enter a category name and valid color")
    try:
        if not category_service.rename_category(category_id, name, description.strip()):
            raise HTTPException(404, "Category not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    category_service.update_category_color(category_id, color)
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/categories/{category_id}/delete", dependencies=[Depends(csrf_valid)])
def remove_category(category_id: int):
    try:
        deleted = category_service.delete_category(category_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(400, "Category could not be deleted") from exc
    if not deleted:
        raise HTTPException(404, "Category not found")
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/categories/{category_id}/restore", dependencies=[Depends(csrf_valid)])
def restore_category(category_id: int):
    if not category_service.restore_category(category_id):
        raise HTTPException(404, "Category not found")
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/preferences", dependencies=[Depends(csrf_valid)])
def create_preference(description: str = Form(...), category_id: int = Form(...)):
    try:
        preference_service.set_category_preference(description, category_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/preferences/{preference_id}", dependencies=[Depends(csrf_valid)])
def update_preference(preference_id: int, category_id: int = Form(...)):
    existing = preference_service.get_category_preferences()
    preference = next((item for item in existing if item["id"] == preference_id), None)
    if preference is None:
        raise HTTPException(404, "Preference not found")
    preference_service.set_category_preference(preference["normalized_description"], category_id)
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/preferences/{preference_id}/delete", dependencies=[Depends(csrf_valid)])
def remove_preference(preference_id: int):
    if not preference_service.delete_category_preference(preference_id):
        raise HTTPException(404, "Preference not found")
    return RedirectResponse("/settings", status_code=303)


def _valid_color(value: str) -> bool:
    return len(value) == 7 and value.startswith("#") and all(char in "0123456789abcdefABCDEF" for char in value[1:])
