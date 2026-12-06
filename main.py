import os
import re
import json
import time
import asyncio
import sqlite3
import logging
import threading

from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

import requests

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)


# =====================================================
# 1. ENVIRONMENT CONFIGURATION
# =====================================================

def load_dotenv_file(path: str = ".env") -> None:
    if not os.path.exists(path):
        return

    with open(path, "r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()

            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")

            if key and key not in os.environ:
                os.environ[key] = value


load_dotenv_file()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = (
    os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    .strip()
    .removeprefix("models/")
)

TRANSLATION_PROVIDER = os.getenv("TRANSLATION_PROVIDER", "auto").strip().lower()

PORT = int(os.getenv("PORT", "10000"))
DB_PATH = os.getenv("DB_PATH", "bot_data.db")

MAX_INPUT_CHARS = 4000
MAX_CACHE_SIZE = 1000
MAX_HISTORY = 10
API_TIMEOUT = 30

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing!")

if TRANSLATION_PROVIDER not in ("auto", "openai", "gemini"):
    raise ValueError("Invalid TRANSLATION_PROVIDER")

if TRANSLATION_PROVIDER == "openai" and not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY is missing!")

if TRANSLATION_PROVIDER == "gemini" and not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing!")

if TRANSLATION_PROVIDER == "auto":
    if not OPENAI_API_KEY and not GEMINI_API_KEY:
        raise RuntimeError("No AI provider API key configured!")


# =====================================================
# 2. LOGGING
# =====================================================

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("LanguageAssistant")


# =====================================================
# 3. LANGUAGE AND MODE CONFIGURATION
# =====================================================

ETHIOPIC_RE = re.compile(r"[\u1200-\u137F]")

DEFAULT_MODE = "translate"
DEFAULT_LANG = "auto"

MODES = {
    "translate": "🌍 Translation",
    "grammar": "✍️ Grammar Correction",
    "explain": "📖 Explain Text",
    "chat": "💬 AI Chat",
    "tutor": "🎓 English Tutor",
}

LANGUAGES = {
    "auto": "🔄 Auto Detect",
    "am": "🇪🇹 Amharic",
    "en": "🇬🇧 English",
}


def resolve_target_lang(text: str, language: str) -> str:
    if language in ("am", "en"):
        return language

    return "en" if ETHIOPIC_RE.search(text) else "am"


# =====================================================
# 4. SMART CACHE
# =====================================================

cache = OrderedDict()


def cache_get(key):
    if key not in cache:
        return None

    cache.move_to_end(key)
    return cache[key]


def cache_set(key, value):
    cache[key] = value
    cache.move_to_end(key)

    while len(cache) > MAX_CACHE_SIZE:
        cache.popitem(last=False)


# =====================================================
# 5. DATABASE
# =====================================================

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.execute("PRAGMA busy_timeout = 20000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                target_lang TEXT NOT NULL DEFAULT 'auto',
                mode TEXT NOT NULL DEFAULT 'translate'
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS translation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                original_text TEXT NOT NULL,
                result_text TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_history_user
            ON translation_history(user_id, id DESC)
            """
        )

        conn.commit()


def get_user_settings(user_id: int):
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT target_lang, mode
            FROM user_settings
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()

    if row:
        language, mode = row

        if language not in LANGUAGES:
            language = DEFAULT_LANG

        if mode not in MODES:
            mode = DEFAULT_MODE

        return language, mode

    return DEFAULT_LANG, DEFAULT_MODE


def set_user_settings(
    user_id: int,
    language: Optional[str] = None,
    mode: Optional[str] = None,
):
    current_language, current_mode = get_user_settings(user_id)

    language = language or current_language
    mode = mode or current_mode

    if language not in LANGUAGES or mode not in MODES:
        raise ValueError("Invalid user settings")

    with get_db() as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO user_settings(user_id, target_lang, mode)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id)
                DO UPDATE SET
                    target_lang = excluded.target_lang,
                    mode = excluded.mode
                """,
                (user_id, language, mode),
            )


def save_history(user_id, original, result, mode):
    with get_db() as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO translation_history
                (user_id, original_text, result_text, mode)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, original, result, mode),
            )

            conn.execute(
                """
                DELETE FROM translation_history
                WHERE user_id = ?
                AND id NOT IN (
                    SELECT id FROM translation_history
                    WHERE user_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                )
                """,
                (user_id, user_id, MAX_HISTORY),
            )


def get_history(user_id):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT original_text, result_text, mode, created_at
            FROM translation_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, MAX_HISTORY),
        ).fetchall()

    return rows


def clear_history(user_id):
    with get_db() as conn:
        with conn:
            conn.execute(
                "DELETE FROM translation_history WHERE user_id = ?",
                (user_id,),
            )


# =====================================================
# 6. AI PROMPT ENGINE
# =====================================================

def build_prompt(text, mode, language):
    target = resolve_target_lang(text, language)

    if mode == "translate":
        target_name = "Amharic" if target == "am" else "English"

        return f"""
You are a professional Amharic-English translator.

Translate the text below into {target_name}.

Requirements:
- Preserve the original meaning.
- Use natural, fluent language.
- Preserve names, numbers and dates.
- Do not add information.
- Do not omit important information.
- Preserve the original formatting where possible.
- Return only the translated text.

TEXT:
{text}
"""

    if mode == "grammar":
        return f"""
You are a professional English grammar teacher.

Analyze and correct the following text.

Requirements:
1. Show the corrected sentence.
2. Explain the grammar mistakes.
3. Explain why the correction is necessary.
4. Provide a natural alternative if useful.
5. Explain in Amharic when appropriate.
6. Do not change the intended meaning.

TEXT:
{text}
"""

    if mode == "explain":
        return f"""
You are an expert English and Amharic language teacher.

Explain the following text clearly.

Include:
1. Meaning.
2. Important vocabulary.
3. Sentence structure.
4. Practical examples.
5. Amharic explanation when useful.

TEXT:
{text}
"""

    if mode == "chat":
        return f"""
You are a professional bilingual AI assistant.

Communicate naturally in Amharic and English.
Answer the user's question accurately.
Explain difficult topics step by step.
Be concise but useful.
Use examples when appropriate.

USER:
{text}
"""

    if mode == "tutor":
        return f"""
You are an experienced English language tutor.

Help the student improve English.

Requirements:
1. Correct mistakes politely.
2. Explain corrections in Amharic.
3. Provide natural English examples.
4. Teach useful vocabulary.
5. Ask one practice question when appropriate.
6. Gradually increase difficulty.
7. Encourage practical English communication.

STUDENT:
{text}
"""

    raise ValueError("Unsupported AI mode")


# =====================================================
# 7. OPENAI PROVIDER
# =====================================================

def translate_with_openai(prompt: str) -> str:
    if not OPENAI_API_KEY:
        raise RuntimeError("OpenAI API key missing")

    url = "https://api.openai.com/v1/chat/completions"

    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": OPENAI_MODEL,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a professional bilingual language assistant. "
                    "Follow the requested task accurately."
                ),
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
    }

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=API_TIMEOUT,
    )

    response.raise_for_status()

    data = response.json()
    choices = data.get("choices", [])

    if not choices:
        raise RuntimeError("OpenAI returned no result")

    result = (
        choices[0]
        .get("message", {})
        .get("content", "")
        .strip()
    )

    if not result:
        raise RuntimeError("Empty OpenAI response")

    return result


# =====================================================
# 8. GEMINI PROVIDER
# =====================================================

def translate_with_gemini(prompt: str) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini API key missing")

    url = (
        "https://generativelanguage.googleapis.com/"
        f"v1beta/models/{GEMINI_MODEL}:generateContent"
    )

    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
        },
    }

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=API_TIMEOUT,
    )

    response.raise_for_status()

    data = response.json()
    candidates = data.get("candidates", [])

    if not candidates:
        raise RuntimeError("Gemini returned no result")

    parts = (
        candidates[0]
        .get("content", {})
        .get("parts", [])
    )

    result = "".join(
        part.get("text", "")
        for part in parts
    ).strip()

    if not result:
        raise RuntimeError("Empty Gemini response")

    return result


# =====================================================
# 9. AI PROVIDER MANAGER
# =====================================================

def generate_ai_response(prompt: str) -> str:
    providers = []

    if TRANSLATION_PROVIDER == "openai":
        providers = ["openai"]

    elif TRANSLATION_PROVIDER == "gemini":
        providers = ["gemini"]

    else:
        if OPENAI_API_KEY:
            providers.append("openai")

        if GEMINI_API_KEY:
            providers.append("gemini")

    errors = []

    for provider in providers:
        try:
            logger.info("Using AI provider: %s", provider)

            if provider == "openai":
                return translate_with_openai(prompt)

            if provider == "gemini":
                return translate_with_gemini(prompt)

        except requests.exceptions.HTTPError as error:
            status = (
                error.response.status_code
                if error.response is not None
                else 0
            )

            logger.warning(
                "%s HTTP error: %s",
                provider,
                status,
            )

            # Do not retry authentication or invalid-request errors
            if status in (400, 401, 403):
                raise RuntimeError(
                    f"{provider} configuration or request error"
                ) from error

            errors.append(provider)

        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
        ) as error:
            logger.warning(
                "%s network error: %s",
                provider,
                type(error).__name__,
            )
            errors.append(provider)

        except Exception:
            logger.exception("%s provider failed", provider)
            errors.append(provider)

    raise RuntimeError(
        "All configured AI providers failed: "
        + ", ".join(errors)
    )


# =====================================================
# 10. MAIN AI PROCESSING
# =====================================================

async def process_text(text, mode, language):
    target = (
        resolve_target_lang(text, language)
        if mode == "translate"
        else language
    )

    key = (
        mode,
        target,
        text.strip(),
    )

    if mode == "translate":
        cached = cache_get(key)

        if cached is not None:
            return cached

    prompt = build_prompt(text, mode, language)

    result = await asyncio.to_thread(
        generate_ai_response,
        prompt,
    )

    if mode == "translate":
        cache_set(key, result)

    return result


# =====================================================
# 11. TELEGRAM KEYBOARDS
# =====================================================

def mode_keyboard(current_mode):
    buttons = []

    for key, label in MODES.items():
        prefix = "✅ " if key == current_mode else ""

        buttons.append([
            InlineKeyboardButton(
                prefix + label,
                callback_data=f"mode:{key}",
            )
        ])

    return InlineKeyboardMarkup(buttons)


def language_keyboard(current_language):
    buttons = []

    for key, label in LANGUAGES.items():
        prefix = "✅ " if key == current_language else ""

        buttons.append([
            InlineKeyboardButton(
                prefix + label,
                callback_data=f"lang:{key}",
            )
        ])

    return InlineKeyboardMarkup(buttons)


# =====================================================
# 12. TELEGRAM MESSAGE UTILITIES
# =====================================================

async def send_long_message(message, text):
    limit = 4000

    for index in range(0, len(text), limit):
        chunk = text[index:index + limit]
        await message.reply_text(chunk)


# =====================================================
# 13. START COMMAND
# =====================================================

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    user_id = update.effective_user.id

    language, mode = await asyncio.to_thread(
        get_user_settings,
        user_id,
    )

    welcome = """
ሰላም! Welcome to AI Language Assistant.

እኔ የAI ቋንቋ ረዳትህ ነኝ።

ከታች ያሉትን አገልግሎቶች መጠቀም ትችላለህ፦

🌍 Translation
✍️ Grammar Correction
📖 Text Explanation
💬 AI Chat
🎓 English Tutor

ጽሑፍ ላክልኝ ወይም ከታች ያሉትን Commands ተጠቀም።

/mode - Change AI mode
/lang - Change language
/history - Translation history
/clearhistory - Clear history
/help - Help
"""

    await update.message.reply_text(
        welcome,
        reply_markup=mode_keyboard(mode),
    )


# =====================================================
# 14. HELP COMMAND
# =====================================================

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    help_text = """
AI LANGUAGE ASSISTANT HELP

/start
Start the bot.

/mode
Choose an AI function.

/lang
Choose translation language.

/history
Show recent translation history.

/clearhistory
Delete your history.

/help
Show this help message.

To use the bot:
1. Select a mode.
2. Send your text.
3. Receive your AI response.
"""

    await update.message.reply_text(help_text)


# =====================================================
# 15. MODE COMMAND
# =====================================================

async def mode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    _, mode = await asyncio.to_thread(
        get_user_settings,
        update.effective_user.id,
    )

    await update.message.reply_text(
        "የAI አገልግሎት ይምረጡ፦",
        reply_markup=mode_keyboard(mode),
    )


# =====================================================
# 16. LANGUAGE COMMAND
# =====================================================

async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    language, _ = await asyncio.to_thread(
        get_user_settings,
        update.effective_user.id,
    )

    await update.message.reply_text(
        "የትርጉም ቋንቋ ይምረጡ፦",
        reply_markup=language_keyboard(language),
    )


# =====================================================
# 17. CALLBACK HANDLER
# =====================================================

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if not query or not query.data or not update.effective_user:
        return

    await query.answer()

    user_id = update.effective_user.id

    if query.data.startswith("mode:"):
        selected = query.data.split(":", 1)[1]

        if selected not in MODES:
            return

        await asyncio.to_thread(
            set_user_settings,
            user_id,
            None,
            selected,
        )

        await query.edit_message_text(
            f"የተመረጠው Mode: {MODES[selected]}",
            reply_markup=mode_keyboard(selected),
        )

    elif query.data.startswith("lang:"):
        selected = query.data.split(":", 1)[1]

        if selected not in LANGUAGES:
            return

        await asyncio.to_thread(
            set_user_settings,
            user_id,
            selected,
            None,
        )

        await query.edit_message_text(
            f"የተመረጠው Language: {LANGUAGES[selected]}",
            reply_markup=language_keyboard(selected),
        )


# =====================================================
# 18. MESSAGE HANDLER
# =====================================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if (
        not update.message
        or not update.message.text
        or not update.effective_user
    ):
        return

    text = update.message.text.strip()

    if not text:
        return

    if len(text) > MAX_INPUT_CHARS:
        await update.message.reply_text(
            f"ጽሑፉ በጣም ረጅም ነው። "
            f"እስከ {MAX_INPUT_CHARS} characters ድረስ ብቻ ላክ።"
        )
        return

    user_id = update.effective_user.id

    language, mode = await asyncio.to_thread(
        get_user_settings,
        user_id,
    )

    status = await update.message.reply_text(
        "⏳ AI is processing your request..."
    )

    try:
        result = await process_text(
            text,
            mode,
            language,
        )

        if not result:
            result = "ምላሽ አልተገኘም።"

        await asyncio.to_thread(
            save_history,
            user_id,
            text,
            result,
            mode,
        )

        await status.delete()

        await send_long_message(
            update.message,
            result,
        )

    except Exception:
        logger.exception("Message processing failed")

        try:
            await status.edit_text(
                "ይቅርታ፣ አሁን ጥያቄህን ማስኬድ አልቻልኩም። "
                "እባክህ ትንሽ ቆይተህ እንደገና ሞክር።"
            )
        except Exception:
            pass


# =====================================================
# 19. HISTORY COMMAND
# =====================================================

async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    rows = await asyncio.to_thread(
        get_history,
        update.effective_user.id,
    )

    if not rows:
        await update.message.reply_text(
            "እስካሁን የተቀመጠ History የለም።"
        )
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

    await send_long_message(
        update.message,
        "\n".join(output),
    )


# =====================================================
# 20. CLEAR HISTORY COMMAND
# =====================================================

async def clearhistory_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return

    await asyncio.to_thread(
        clear_history,
        update.effective_user.id,
    )

    await update.message.reply_text(
        "የትርጉም History ተሰርዟል።"
    )


# =====================================================
# 21. ERROR HANDLER
# =====================================================

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    error = context.error

    if isinstance(error, (TimedOut, NetworkError)):
        logger.warning("Telegram network issue: %s", error)
        return

    logger.error(
        "Unexpected Telegram error",
        exc_info=error,
    )


# =====================================================
# 22. RENDER HEALTH SERVER
# =====================================================

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/", "/health"):
            self.send_error(404)
            return

        body = json.dumps({
            "status": "ok",
            "service": "AI Language Assistant",
            "version": "2.0",
            "timestamp": int(time.time()),
        }).encode("utf-8")

        self.send_response(200)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )
        self.send_header(
            "Content-Length",
            str(len(body)),
        )
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        return


def start_health_server():
    server = ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        HealthHandler,
    )

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
    )

    thread.start()

    logger.info("Health server running on port %s", PORT)


# =====================================================
# 23. APPLICATION STARTUP
# =====================================================

def main():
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
    application.add_handler(CommandHandler("mode", mode_cmd))
    application.add_handler(CommandHandler("lang", lang_cmd))
    application.add_handler(CommandHandler("history", history_cmd))
    application.add_handler(CommandHandler("clearhistory", clearhistory_cmd))
    application.add_handler(
        CallbackQueryHandler(
            callback_handler,
            pattern=r"^(mode|lang):",
        )
    )
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message,
        )
    )
    application.add_error_handler(error_handler)

    logger.info("AI Language Assistant 2.0 starting...")

    application.run_polling(
        bootstrap_retries=-1,
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()