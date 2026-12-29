import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.database import initialize_database
from app.web.routes import router

WEB_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    if app.state.initialize_database:
        initialize_database()
    yield


def create_app(initialize: bool = True) -> FastAPI:
    app = FastAPI(title="BudgetApp", lifespan=lifespan)
    app.state.initialize_database = initialize
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    app.include_router(router)
    app.state.templates = Jinja2Templates(directory=WEB_DIR / "templates")
    app.state.templates.env.filters["money"] = lambda cents: f"{'−' if cents < 0 else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"

    @app.middleware("http")
    async def csrf_cookie(request: Request, call_next):
        token = request.cookies.get("budget_csrf") or secrets.token_urlsafe(32)
        request.state.csrf_token = token
        response = await call_next(request)
        if request.cookies.get("budget_csrf") != token:
            response.set_cookie("budget_csrf", token, httponly=False, samesite="strict", secure=False,
                                path="/")
        return response

    return app


app = create_app()
