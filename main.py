import os
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

load_dotenv()

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
USER_ID = int(os.environ["TELEGRAM_USER_ID"])

AUTHORIZED = filters.User(user_id=USER_ID) & filters.ChatType.PRIVATE


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Budget bot is online!")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message.text

    print(f"Received: {message}")
    print(f"User ID: {update.effective_user.id}")

    await update.message.reply_text(f"You sent: {message}")


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(
        CommandHandler("start", start, filters=AUTHORIZED)
    )

    app.add_handler(
        MessageHandler(
            AUTHORIZED & filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    print("Starting budget bot...")
    app.run_polling()

if __name__ == "__main__":
    main()