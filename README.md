# AI Language Assistant (English ↔ Amharic Telegram Bot)

A fast, bilingual **English ↔ Amharic** AI Language Assistant Telegram bot supporting translation, grammar correction, word/phrase explanation, conversational AI chat with memory, and English tutoring.

Developed by **Habtie Tesfaw | ሐብቴ ተስፋው**

## Features

- **5 Language Modes:**
  - **Translate** (including Latin-transliterated Amharic like `lemn`, `mn`, `selam`, `ere gud`)
  - **Grammar & Spelling**
  - **Explain**
  - **AI Chat** (with last 6 turns of per-user memory)
  - **English Tutor**
- **Multi-Provider AI Fallback (`auto` mode):** `Gemini` -> `Groq` -> `OpenRouter` -> `OpenAI` with 60s cooldown on failing providers
- **Output Quality Guard (`guard.py`):** strips accidental Markdown/preambles, rejects empty replies, Cyrillic/CJK hallucinations, and broken mixed-script tokens while allowing uppercase tech acronyms with Amharic suffixes (`APIው`, `PDFን`)
- **Keep-Alive Health Server (`health.py`):** lightweight HTTP server serving `200 OK` on `/` and `/health` with optional self-ping thread for Render
- **Admin Monitoring:** `/status` reports uptime, provider setup, cache stats, and runtime metrics for bot admins

## Bot Commands

| Command | Description |
| --- | --- |
| `/start` | Start the bot and view welcome message |
| `/mode` | Switch between the 5 language modes |
| `/lang` | Switch preferred language / direction |
| `/history` | View recent conversation or translation history |
| `/clearhistory` | Clear your stored history and memory |
| `/help` | Show help and usage instructions |
| `/status` | Report uptime, provider setup, cache stats, and runtime metrics (admins only) |

## Tech Stack

- **Python 3**
- **`python-telegram-bot`**
- **Google Gemini / Groq / OpenRouter / OpenAI**
- **SQLite**
- **Render**

## Environment Variables

| Variable | Description |
| --- | --- |
| `BOT_TOKEN` | Telegram bot token (required) |
| `TRANSLATION_PROVIDER` | AI provider selection (`auto`, `gemini`, `groq`, `openrouter`, or `openai`) |
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL` | Primary Google Gemini model name |
| `GEMINI_FALLBACK_MODEL` | Fallback Google Gemini model name |
| `GROQ_API_KEY` | Groq API key |
| `GROQ_MODEL` | Groq model name |
| `OPENROUTER_API_KEY` | OpenRouter API key |
| `OPENROUTER_MODEL` | OpenRouter model name |
| `OPENAI_API_KEY` | OpenAI API key |
| `ADMIN_USER_ID` | Admin Telegram user ID(s) for `/status` (also supports `ADMIN_ID` and `ADMIN_IDS`) |
| `KEEP_ALIVE_URL` | Optional URL for keep-alive self-ping (defaults to `RENDER_EXTERNAL_URL`) |
| `KEEP_ALIVE_INTERVAL` | Self-ping interval in seconds (default `600`, min `60`) |
| `PORT` | Port for the health check HTTP server (default `10000`) |

> **Security Warning:** Never commit `.env` or tokens to the repository. If a bot token is accidentally exposed, revoke it immediately via `@BotFather` using `/revoke`.

## Local Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/habte-mariam/TranslatorBot
   cd TranslatorBot
   ```
2. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Configure your environment variables (e.g. in a `.env` file).
5. Run the bot:
   ```bash
   python main.py
   ```

## Deployment (Render)

1. Create a new **Web Service** on Render connected to this repository.
2. Set the **Build Command**:
   ```bash
   pip install -r requirements.txt
   ```
3. Set the **Start Command**:
   ```bash
   python main.py
   ```
4. Add the required **Environment Variables** in the Render dashboard.
5. *(Optional)* Set up an external uptime monitor pinging your `/health` endpoint every 10 minutes.

## Developer

**Habtie Tesfaw | ሐብቴ ተስፋው**
