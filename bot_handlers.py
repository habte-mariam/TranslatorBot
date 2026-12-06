import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import ContextTypes

from config import LANGUAGES, MAX_INPUT_CHARS, MODES
from database import clear_history, get_history, get_user_settings, save_history, set_user_settings
from admin import format_status_report, is_admin
from providers import get_status_snapshot, process_text

logger = logging.getLogger("LanguageAssistant.Handlers")


def mode_keyboard(current_mode: str) -> InlineKeyboardMarkup:
    buttons = []
    for key, label in MODES.items():
        prefix = "✅ " if key == current_mode else ""
        buttons.append([InlineKeyboardButton(prefix + label, callback_data=f"mode:{key}")])
    return InlineKeyboardMarkup(buttons)


def language_keyboard(current_language: str) -> InlineKeyboardMarkup:
    buttons = []
    for key, label in LANGUAGES.items():
        prefix = "✅ " if key == current_language else ""
        buttons.append([InlineKeyboardButton(prefix + label, callback_data=f"lang:{key}")])
    return InlineKeyboardMarkup(buttons)


async def send_long_message(message, text: str) -> None:
    limit = 4000
    for index in range(0, len(text), limit):
        await message.reply_text(text[index : index + limit])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    user_id = update.effective_user.id
    language, mode = await asyncio.to_thread(get_user_settings, user_id)

    welcome = f"""
ሰላም! Welcome to AI Language Assistant.

እኔ የAI ቋንቋ ረዳትዎ ነኝ።
አሁን ያለው Mode: {MODES[mode]}
አሁን ያለው Language: {LANGUAGES[language]}

ከታች ያሉትን አገልግሎቶች መጠቀም ይችላሉ፦
🌍 Translation
✍️ Grammar Correction
📖 Explain Text
💬 AI Chat
🎓 English Tutor

/mode - Change AI mode
/lang - Change language
/history - Translation history
/clearhistory - Clear history
/help - Help
"""
    await update.message.reply_text(welcome, reply_markup=mode_keyboard(mode))


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    help_text = """
AI LANGUAGE ASSISTANT HELP

/start - Start and show current settings
/mode - Choose AI mode
/lang - Choose translation language
/history - View recent history
/clearhistory - Delete history
/help - Show this help message
"""
    await update.message.reply_text(help_text)


async def mode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    _, mode = await asyncio.to_thread(get_user_settings, update.effective_user.id)
    await update.message.reply_text("የAI አገልግሎት ይምረጡ፦", reply_markup=mode_keyboard(mode))


async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    language, _ = await asyncio.to_thread(get_user_settings, update.effective_user.id)
    await update.message.reply_text("የትርጉም ቋንቋ ይምረጡ፦", reply_markup=language_keyboard(language))


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not update.effective_user:
        return

    await query.answer()
    user_id = update.effective_user.id

    if query.data.startswith("mode:"):
        selected = query.data.split(":", 1)[1]
        if selected not in MODES:
            return
        await asyncio.to_thread(set_user_settings, user_id, None, selected)
        await query.edit_message_text(
            f"የተመረጠው Mode: {MODES[selected]}",
            reply_markup=mode_keyboard(selected),
        )

    elif query.data.startswith("lang:"):
        selected = query.data.split(":", 1)[1]
        if selected not in LANGUAGES:
            return
        await asyncio.to_thread(set_user_settings, user_id, selected, None)
        await query.edit_message_text(
            f"የተመረጠው Language: {LANGUAGES[selected]}",
            reply_markup=language_keyboard(selected),
        )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text or not update.effective_user:
        return

    text = update.message.text.strip()
    if not text:
        return

    if len(text) > MAX_INPUT_CHARS:
        await update.message.reply_text(
            f"ጽሑፉ በጣም ረጅም ነው። እስከ {MAX_INPUT_CHARS} characters ድረስ ብቻ ይላኩ።"
        )
        return

    user_id = update.effective_user.id
    language, mode = await asyncio.to_thread(get_user_settings, user_id)

    status = await update.message.reply_text("⏳ AI is processing your request...")

    try:
        result = await process_text(text, mode, language, user_id=user_id)
        if not result:
            result = "ምላሽ አልተገኘም።"

        await asyncio.to_thread(save_history, user_id, text, result, mode)
        await status.delete()
        await send_long_message(update.message, result)

    except Exception:
        logger.exception("Message processing failed")
        try:
            await status.edit_text(
                "ይቅርታ፣ አሁን ጥያቄዎን ማስኬድ አልቻልኩም። እባክዎ ትንሽ ቆይተው እንደገና ይሞክሩ።"
            )
        except Exception:
            pass


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    rows = await asyncio.to_thread(get_history, update.effective_user.id)
    if not rows:
        await update.message.reply_text("እስካሁን የተቀመጠ History የለም።")
        return

    output = ["📚 YOUR RECENT HISTORY\n"]
    for index, row in enumerate(rows, 1):
        original, result, mode, created = row
        output.append(
            f"{index}. {MODES.get(mode, mode)}\n"
            f"Input: {original[:250]}\n"
            f"Output: {result[:350]}\n"
            f"Date: {created}\n"
        )

    await send_long_message(update.message, "\n".join(output))


async def clearhistory_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    await asyncio.to_thread(clear_history, update.effective_user.id)
    await update.message.reply_text("የትርጉም History ተሰርዟል።")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = context.error
    if isinstance(error, (TimedOut, NetworkError)):
        logger.warning("Telegram network issue: %s", error)
        return
    logger.error("Unexpected Telegram error", exc_info=error)


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    user_id = user.id if user else None
    if not is_admin(user_id):
        if update.message:
            await update.message.reply_text("ይህ ትዕዛዝ ለአስተዳዳሪዎች ብቻ ነው።")
        return

    snap = get_status_snapshot()
    report = format_status_report(
        provider=snap["provider"],
        primary_model=snap["primary_model"],
        fallback_model=snap["fallback_model"],
        cache_size=snap["cache_size"],
    )
    if update.message:
        await update.message.reply_text(report, parse_mode="Markdown")
