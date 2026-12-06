import os
import asyncio
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)


def load_dotenv_file(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            clean_key = key.strip()
            clean_val = val.strip().strip('"').strip("'")
            if clean_key and clean_key not in os.environ:
                os.environ[clean_key] = clean_val


load_dotenv_file()

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
CONFIGURED_MODEL = os.environ.get("GEMINI_MODEL", "").strip().removeprefix("models/")
PORT = int(os.environ.get("PORT", "10000"))

DEFAULT_LANG = "am"
LANG_LABELS = {
    "am": "አማርኛ (Amharic)",
    "en": "እንግሊዝኛ (English)",
}
CANDIDATE_MODELS = [
    m
    for m in [
        CONFIGURED_MODEL,
        "gemma-4-26b-a4b-it",
        "gemini-flash-lite-latest",
        "gemini-3.8-flash",
    ]
    if m
]

DB_PATH = "bot_data.db"
cache: dict[tuple[str, str], str] = {}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK")

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


def start_health_server() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Health server listening on port {PORT}...")


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                target_lang TEXT NOT NULL
            )
            """
        )
        conn.commit()


def get_user_lang(user_id: int) -> str:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT target_lang FROM user_settings WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if row and row[0] in LANG_LABELS:
        return row[0]
    return DEFAULT_LANG


def set_user_lang(user_id: int, lang: str) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO user_settings (user_id, target_lang)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET target_lang = excluded.target_lang
            """,
            (user_id, lang),
        )
        conn.commit()


def get_lang_keyboard(current_lang: str) -> InlineKeyboardMarkup:
    am_text = "✅ አማርኛ (Amharic)" if current_lang == "am" else "አማርኛ (Amharic)"
    en_text = "✅ እንግሊዝኛ (English)" if current_lang == "en" else "እንግሊዝኛ (English)"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(am_text, callback_data="set_lang:am"),
                InlineKeyboardButton(en_text, callback_data="set_lang:en"),
            ]
        ]
    )


def translate_with_gemini_sync(text: str, target_lang: str) -> str:
    target_name = "Amharic" if target_lang == "am" else "English"
    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    prompt = (
        f"Translate the following text into natural, accurate {target_name}. "
        "Return ONLY the translated text without explanations or extra formatting.\n\n"
        f"Text:\n{text}"
    )
    payload = {
        "contents": [
            {
                "parts": [{"text": prompt}]
            }
        ]
    }

    last_err: Exception | None = None
    for model_name in CANDIDATE_MODELS:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent"
        )
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        if resp.status_code == 404:
            last_err = requests.HTTPError(
                f"404 for {model_name}: {resp.text[:300]}", response=resp
            )
            continue
        if not resp.ok:
            raise requests.HTTPError(
                f"{resp.status_code} for {model_name}: {resp.text[:400]}",
                response=resp,
            )

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts).strip()

    if last_err:
        raise last_err
    return ""


async def translate_text(text: str, target_lang: str) -> str:
    key = (target_lang, text.strip().lower())
    if key in cache:
        return cache[key]

    result = await asyncio.to_thread(translate_with_gemini_sync, text, target_lang)
    if result:
        cache[key] = result
    return result


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return
    lang = get_user_lang(update.effective_user.id)
    await update.message.reply_text(
        f"ሰላም! ጽሑፍ ላክልኝ፣ ወደ {LANG_LABELS[lang]} እተረጉምልሃለሁ።\n"
        "ቋንቋ ለመቀየር /lang ይጠቀሙ።"
    )


async def lang_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return
    current_lang = get_user_lang(update.effective_user.id)
    await update.message.reply_text(
        "የትርጉም ቋንቋ ይምረጡ፦",
        reply_markup=get_lang_keyboard(current_lang),
    )


async def lang_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not update.effective_user:
        return

    await query.answer()
    if query.data.startswith("set_lang:"):
        chosen = query.data.split(":", 1)[1]
        if chosen in LANG_LABELS:
            set_user_lang(update.effective_user.id, chosen)
            await query.edit_message_text(
                f"የተመረጠው ቋንቋ፦ {LANG_LABELS[chosen]}",
                reply_markup=get_lang_keyboard(chosen),
            )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text or not update.effective_user:
        return

    text = update.message.text.strip()
    if not text:
        return

    target_lang = get_user_lang(update.effective_user.id)
    try:
        translated = await translate_text(text, target_lang)
        await update.message.reply_text(translated or "ትርጉም አልተገኘም።")
    except Exception as err:
        print(f"Gemini translation error: {err}")
        await update.message.reply_text(
            "ይቅርታ፣ አሁን መተርጎም አልቻልኩም። እባክህ ትንሽ ቆይተህ እንደገና ሞክር።"
        )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, (TimedOut, NetworkError)):
        print(f"Network/Timeout notice: {context.error}")
        return
    print(f"Unexpected error: {context.error}")


def main() -> None:
    init_db()
    start_health_server()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .connect_timeout(20.0)
        .read_timeout(30.0)
        .write_timeout(30.0)
        .get_updates_connect_timeout(20.0)
        .get_updates_read_timeout(30.0)
        .build()
    )

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("lang", lang_cmd))
    app.add_handler(CallbackQueryHandler(lang_callback, pattern="^set_lang:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_error_handler(error_handler)

    print("Translation Bot ስራ ጀምሯል...")
    app.run_polling(bootstrap_retries=-1)


if __name__ == "__main__":
    main()
