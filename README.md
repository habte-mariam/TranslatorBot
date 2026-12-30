# TranslatorBot

Bilingual AI Language Assistant Telegram bot supporting translation, grammar correction, text explanation, AI chat, and English tutoring.

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Configure environment variables (or create a `.env` file).
3. Run the bot:
   ```bash
   python main.py
   ```

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `BOT_TOKEN` | — | Telegram bot token (required) |
| `TRANSLATION_PROVIDER` | `auto` | Provider selection: `auto`, `openai`, or `gemini` |
| `OPENAI_API_KEY` | — | OpenAI API key |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI model name |
| `GEMINI_API_KEY` | — | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary Gemini model name |
| `GEMINI_FALLBACK_MODEL` | `""` | Optional fallback Gemini model name |
| `ADMIN_USER_ID` | — | Comma-separated Telegram user IDs allowed to run `/status` |
| `PORT` | `10000` | Port for the health check HTTP server |
| `DB_PATH` | `bot_data.db` | Path to the SQLite database file |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

## Commands

- `/start` — Start the bot and show current settings
- `/mode` — Choose AI mode (Translation, Grammar Correction, Explain Text, AI Chat, English Tutor)
- `/lang` — Choose translation language
- `/history` — View recent history
- `/clearhistory` — Clear saved history
- `/status` — Show bot status and usage stats (admin only)
- `/help` — Show help message
