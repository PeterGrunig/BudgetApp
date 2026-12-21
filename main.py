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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Budget bot is online!")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message.text

    print(f"Received: {message}")
    print(f"User ID: {update.effective_user.id}")

    await update.message.reply_text(f"You sent: {message}")


def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )

    print("Starting budget bot...")
    app.run_polling()


if __name__ == "__main__":
    main()