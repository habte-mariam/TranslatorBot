import os
import re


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
    os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    .strip()
    .removeprefix("models/")
)
GEMINI_FALLBACK_MODEL = (
    os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
    .strip()
    .removeprefix("models/")
)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()

TRANSLATION_PROVIDER = os.getenv("TRANSLATION_PROVIDER", "auto").strip().lower()

PORT = int(os.getenv("PORT", "10000"))
DB_PATH = os.getenv("DB_PATH", "bot_data.db")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

MAX_INPUT_CHARS = 4000
MAX_CACHE_SIZE = 1000
MAX_HISTORY = 10
API_TIMEOUT = 12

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


def validate_config() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing!")

    if TRANSLATION_PROVIDER not in ("auto", "openai", "gemini"):
        raise ValueError("Invalid TRANSLATION_PROVIDER")

    if TRANSLATION_PROVIDER == "openai" and not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is missing!")

    if TRANSLATION_PROVIDER == "gemini" and not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing!")

    if TRANSLATION_PROVIDER == "auto" and not OPENAI_API_KEY and not GEMINI_API_KEY:
        raise RuntimeError("No AI provider API key configured!")


def resolve_target_lang(text: str, language: str) -> str:
    if language in ("am", "en"):
        return language

    return "en" if ETHIOPIC_RE.search(text) else "am"
