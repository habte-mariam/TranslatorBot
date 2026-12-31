"""Admin check, /status, typing + reply handling, /health (python-telegram-bot v20+)."""

import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

import ai_client
from guard import split_message

log = logging.getLogger("bot")


def admin_ids() -> set[int]:
    raw = f"{os.getenv('ADMIN_ID', '')},{os.getenv('ADMIN_IDS', '')}"
    ids = set()
    for item in re.split(r"[,;\s]+", raw):
        item = item.strip("\"'[]")
        if item.isdigit():
            ids.add(int(item))
        elif item:
            log.warning("Ignored a non-numeric admin ID entry")
    return ids


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user, message = update.effective_user, update.effective_message
    if not user or not message:
        return
    if user.id not in admin_ids():
        log.info("/status denied for user id %s", user.id)
        await message.reply_text("This command is restricted to bot admins.")
        return
    cooling = ", ".join(f"{p} ({s}s)" for p, s in ai_client.cooldowns().items())
    last = ai_client.last_latency
    await message.reply_text(
        f"Order: {' -> '.join(ai_client.provider_order())}\n"
        f"Configured: {', '.join(ai_client.configured()) or 'none'}\n"
        f"Cooldown: {cooling or 'none'}\n"
        f"Last response: {f'{last[0]} {last[1]:.2f}s' if last else 'none yet'}"
    )


async def reply_with_ai(update: Update, text: str, mode: str, language: str) -> None:
    """Call this from your existing command and message handlers."""
    message = update.effective_message
    if not message or not (text or "").strip():
        return
    try:
        await message.chat.send_action(ChatAction.TYPING)
    except Exception as exc:  # a failed indicator must not block the reply
        log.warning("typing action failed: %s", type(exc).__name__)
    try:
        answer = await ai_client.generate(text, mode, language)
    except ai_client.AIUnavailable:
        answer = "I couldn't get a reliable answer. Please try again in a minute."
    except Exception as exc:
        log.error("reply failed: %s", type(exc).__name__)
        answer = "Something went wrong. Please try again."
    for part in split_message(answer):
        await message.reply_text(part)


class _Health(BaseHTTPRequestHandler):
    def _reply(self, body: bool) -> None:
        ok = self.path.split("?")[0] in ("/", "/health")
        self.send_response(200 if ok else 404)
        self.send_header("Content-Length", "2" if ok else "0")
        self.end_headers()
        if ok and body:
            self.wfile.write(b"ok")

    def do_GET(self) -> None:
        self._reply(True)

    def do_HEAD(self) -> None:
        self._reply(False)

    def log_message(self, *args) -> None:
        pass


def start_health_server() -> None:
    """For polling bots only. Skip if something already listens on PORT."""
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("Process started; health server on port %s", port)
