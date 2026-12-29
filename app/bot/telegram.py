import os

from dotenv import load_dotenv
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          MessageHandler, filters)

from app.bot import handlers
from app.database import initialize_database
from app import models  # noqa: F401 - register all ORM tables before create_all


def build_application(token: str | None = None, authorized_user_id: int | None = None) -> Application:
    load_dotenv()
    initialize_database()
    token = token or os.environ["TELEGRAM_BOT_TOKEN"]
    authorized_user_id = authorized_user_id or int(os.environ["TELEGRAM_USER_ID"])
    app = Application.builder().token(token).build()
    app.bot_data["authorized_user_id"] = authorized_user_id
    for command, callback in (("start", handlers.start), ("help", handlers.help_command),
                              ("categories", handlers.categories_command), ("add", handlers.add_command),
                              ("recent", handlers.recent_command), ("delete", handlers.delete_command),
                              ("budget", handlers.budget_command)):
        app.add_handler(CommandHandler(command, callback))
    app.add_handler(CallbackQueryHandler(handlers.undo_callback, pattern=r"^undo:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.handle_message))
    return app


def run_polling() -> None:
    build_application().run_polling()
