import asyncio
import logging

from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from bot_handlers import (
    callback_handler,
    clearhistory_cmd,
    error_handler,
    handle_message,
    help_cmd,
    history_cmd,
    lang_cmd,
    mode_cmd,
    status_command,
    start_cmd,
)
from config import BOT_TOKEN, LOG_LEVEL, validate_config
from database import init_db
from health import start_health_server

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("LanguageAssistant")


def main() -> None:
    validate_config()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    init_db()
    start_health_server()

    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .connect_timeout(20)
        .read_timeout(30)
        .write_timeout(30)
        .get_updates_connect_timeout(20)
        .get_updates_read_timeout(30)
        .concurrent_updates(8)
        .build()
    )

    application.add_handler(CommandHandler("start", start_cmd))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("mode", mode_cmd))
    application.add_handler(CommandHandler("lang", lang_cmd))
    application.add_handler(CommandHandler("history", history_cmd))
    application.add_handler(CommandHandler("clearhistory", clearhistory_cmd))
    application.add_handler(
        CallbackQueryHandler(callback_handler, pattern=r"^(mode|lang):")
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )
    application.add_error_handler(error_handler)

    logger.info("AI Language Assistant 2.1 starting...")
    application.run_polling(bootstrap_retries=-1, drop_pending_updates=False)


if __name__ == "__main__":
    main()
