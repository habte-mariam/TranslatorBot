import html
import logging
import os
import threading
import time
from collections import Counter

logger = logging.getLogger("LanguageAssistant.Stats")

_START_TIME = time.monotonic()
_LOCK = threading.Lock()

_STATS: dict = {
    "total_requests": 0,
    "cache_hits": 0,
    "api_calls": 0,
    "errors": 0,
    "modes": Counter(),
    "models": Counter(),
    "unique_users": set(),
}


def _parse_admin_ids(raw: str) -> frozenset[int]:
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            ids.add(int(part))
        else:
            logger.warning("Ignoring invalid ADMIN_USER_ID entry: %r", part)
    return frozenset(ids)


_ADMIN_IDS: frozenset[int] = _parse_admin_ids(os.getenv("ADMIN_USER_ID", ""))
if not _ADMIN_IDS:
    logger.warning("ADMIN_USER_ID is not set; /status is disabled for all users.")


def get_admin_user_ids() -> frozenset[int]:
    return _ADMIN_IDS


def is_admin(user_id: int | None) -> bool:
    # Fail closed: no configured admins means nobody is an admin.
    return user_id is not None and user_id in _ADMIN_IDS


def record_request(mode: str, user_id: int | None = None) -> None:
    with _LOCK:
        _STATS["total_requests"] += 1
        _STATS["modes"][mode or "unknown"] += 1
        if user_id is not None:
            _STATS["unique_users"].add(user_id)


def record_cache_hit() -> None:
    with _LOCK:
        _STATS["cache_hits"] += 1


def record_api_call(model_label: str) -> None:
    with _LOCK:
        _STATS["api_calls"] += 1
        _STATS["models"][model_label or "unknown"] += 1


def record_error() -> None:
    with _LOCK:
        _STATS["errors"] += 1


def _format_uptime(seconds: float) -> str:
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    if minutes > 0:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def format_status_report(
    provider: str,
    primary_model: str,
    fallback_model: str,
    cache_size: int,
) -> str:
    """Return an HTML-formatted status report. Send it with parse_mode="HTML"."""
    uptime = _format_uptime(time.monotonic() - _START_TIME)

    with _LOCK:
        total = _STATS["total_requests"]
        hits = _STATS["cache_hits"]
        calls = _STATS["api_calls"]
        errors = _STATS["errors"]
        modes = _STATS["modes"].most_common()
        models = _STATS["models"].most_common()
        unique_users = len(_STATS["unique_users"])

    def esc(value: object) -> str:
        return html.escape(str(value))

    modes_text = ", ".join(f"{esc(k)}: {v}" for k, v in modes) or "None yet"
    models_text = "\n".join(f"  • {esc(k)}: {v}" for k, v in models) or "  • None yet"

    return (
        "📊 <b>Bot Status &amp; Usage</b>\n"
        f"• <b>Uptime:</b> <code>{esc(uptime)}</code>\n"
        f"• <b>Provider:</b> <code>{esc(provider)}</code>\n"
        f"• <b>Primary Model:</b> <code>{esc(primary_model or 'N/A')}</code>\n"
        f"• <b>Fallback Model:</b> <code>{esc(fallback_model or 'N/A')}</code>\n"
        f"• <b>Cache Entries:</b> <code>{cache_size}</code>\n\n"
        "📈 <b>Activity Counts</b>\n"
        f"• <b>Unique Users:</b> <code>{unique_users}</code>\n"
        f"• <b>Total Requests:</b> <code>{total}</code>\n"
        f"• <b>Cache Hits:</b> <code>{hits}</code>\n"
        f"• <b>API Calls:</b> <code>{calls}</code>\n"
        f"• <b>Errors:</b> <code>{errors}</code>\n"
        f"• <b>Modes:</b> <code>{esc(modes_text)}</code>\n\n"
        "🤖 <b>Responses by Model</b>\n"
        f"{models_text}"
    )