import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest, NetworkError, TelegramError
from telegram.ext import ContextTypes

from config import LANGUAGES, MAX_INPUT_CHARS, MODES
from database import clear_history, get_history, get_user_settings, save_history, set_user_settings
from providers import process_text

logger = logging.getLogger("LanguageAssistant.Handlers")

USER_TIMEZONE = ZoneInfo("Africa/Addis_Ababa")
TELEGRAM_MESSAGE_LIMIT = 4000  # Telegram's hard limit is 4096; keep headroom.
HISTORY_INPUT_PREVIEW = 250
HISTORY_OUTPUT_PREVIEW = 350

FAILURE_TEXT = "ይቅርታ፣ አሁን ጥያቄዎን ማስኬድ አልቻልኩም። እባክዎ ትንሽ ቆይተው እንደገና ይሞክሩ።"
NO_RESULT_TEXT = "ምላሽ አልተገኘም።"
TOO_LONG_TEXT = "ጽሑፉ በጣም ረጅም ነው። እስከ {limit} characters ድረስ ብቻ ይላኩ።"


def _keyboard(options: dict[str, str], current: str, prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    ("✅ " if key == current else "") + label,
                    callback_data=f"{prefix}:{key}",
                )
            ]
            for key, label in options.items()
        ]
    )


def mode_keyboard(current_mode: str) -> InlineKeyboardMarkup:
    return _keyboard(MODES, current_mode, "mode")


def language_keyboard(current_language: str) -> InlineKeyboardMarkup:
    return _keyboard(LANGUAGES, current_language, "lang")


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _format_timestamp(raw: str) -> str:
    """Convert a UTC timestamp from SQLite to the user's local time for display."""
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return str(raw)
    return parsed.replace(tzinfo=ZoneInfo("UTC")).astimezone(USER_TIMEZONE).strftime("%Y-%m-%d %H:%M")


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Split text into chunks no longer than limit, preferring newline boundaries."""
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


async def send_long_message(message, text: str) -> None:
    for chunk in split_message(text):
        await message.reply_text(chunk)


async def _safe_edit(message, text: str) -> None:
    try:
        await message.edit_text(text)
    except TelegramError:
        logger.exception("Could not edit status message")


async def _safe_delete(message) -> None:
    try:
        await message.delete()
    except TelegramError:
        logger.warning("Could not delete status message", exc_info=True)


async def _edit_callback_message(query, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await query.edit_message_text(text, reply_markup=markup)
    except BadRequest as error:
        # Tapping the already-selected option produces identical content; that is harmless.
        if "not modified" not in str(error).lower():
            raise


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    language, mode = await asyncio.to_thread(get_user_settings, update.effective_user.id)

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
    action, _, selected = query.data.partition(":")

    if action == "mode" and selected in MODES:
        await asyncio.to_thread(set_user_settings, user_id, None, selected)
        await _edit_callback_message(
            query,
            f"የተመረጠው Mode: {MODES[selected]}",
            mode_keyboard(selected),
        )

    elif action == "lang" and selected in LANGUAGES:
        await asyncio.to_thread(set_user_settings, user_id, selected, None)
        await _edit_callback_message(
            query,
            f"የተመረጠው Language: {LANGUAGES[selected]}",
            language_keyboard(selected),
        )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text or not update.effective_user:
        return

    text = update.message.text.strip()
    if not text:
        return

    if len(text) > MAX_INPUT_CHARS:
        await update.message.reply_text(TOO_LONG_TEXT.format(limit=MAX_INPUT_CHARS))
        return

    user_id = update.effective_user.id
    language, mode = await asyncio.to_thread(get_user_settings, user_id)

    status = await update.message.reply_text("⏳ AI is processing your request...")

    try:
        result = await process_text(text, mode, language)
    except Exception:
        logger.exception("Message processing failed for user %s", user_id)
        await _safe_edit(status, FAILURE_TEXT)
        return

    result = result or NO_RESULT_TEXT

    try:
        await asyncio.to_thread(save_history, user_id, text, result, mode)
    except Exception:
        # The user still gets their translation; a history failure should not hide it.
        logger.exception("Failed to save history for user %s", user_id)

    await send_long_message(update.message, result)
    await _safe_delete(status)


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    entries = await asyncio.to_thread(get_history, update.effective_user.id)
    if not entries:
        await update.message.reply_text("እስካሁን የተቀመጠ History የለም።")
        return

    sections = ["📚 YOUR RECENT HISTORY\n"]
    for index, entry in enumerate(entries, 1):
        sections.append(
            f"{index}. {MODES.get(entry.mode, entry.mode)}\n"
            f"Input: {_truncate(entry.original_text, HISTORY_INPUT_PREVIEW)}\n"
            f"Output: {_truncate(entry.result_text, HISTORY_OUTPUT_PREVIEW)}\n"
            f"Date: {_format_timestamp(entry.created_at)}\n"
        )

    await send_long_message(update.message, "\n".join(sections))


async def clearhistory_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return

    await asyncio.to_thread(clear_history, update.effective_user.id)
    await update.message.reply_text("የትርጉም History ተሰርዟል።")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = context.error
    if isinstance(error, NetworkError):
        logger.warning("Telegram network issue: %s", error)
        return
    logger.error("Unexpected Telegram error", exc_info=error)