import os
import time
from collections import Counter

_START_TIME = time.monotonic()

_STATS = {
    "total_requests": 0,
    "cache_hits": 0,
    "api_calls": 0,
    "errors": 0,
    "modes": Counter(),
    "models": Counter(),
    "unique_users": set(),
}


def get_admin_user_ids() -> set[int]:
    raw = os.getenv("ADMIN_USER_ID", "").strip()
    if not raw:
        return set()
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


def is_admin(user_id: int | None) -> bool:
    admin_ids = get_admin_user_ids()
    if not admin_ids:
        return True
    return user_id in admin_ids


def record_request(mode: str, user_id: int | None = None) -> None:
    _STATS["total_requests"] += 1
    _STATS["modes"][mode or "unknown"] += 1
    if user_id is not None:
        _STATS["unique_users"].add(user_id)


def record_cache_hit() -> None:
    _STATS["cache_hits"] += 1


def record_api_call(model_label: str) -> None:
    _STATS["api_calls"] += 1
    if model_label:
        _STATS["models"][model_label] += 1


def record_error() -> None:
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
    uptime = _format_uptime(time.monotonic() - _START_TIME)
    modes_dict: Counter = _STATS["modes"]
    models_dict: Counter = _STATS["models"]
    unique_users_count = len(_STATS["unique_users"])

    modes_text = (
        ", ".join(f"{k}: {v}" for k, v in modes_dict.most_common())
        if modes_dict
        else "None yet"
    )
    models_text = (
        "\n".join(f"  • {k}: {v}" for k, v in models_dict.most_common())
        if models_dict
        else "  • None yet"
    )

    return (
        "📊 *Bot Status & Usage*\n"
        f"• *Uptime:* `{uptime}`\n"
        f"• *Provider:* `{provider}`\n"
        f"• *Primary Model:* `{primary_model or 'N/A'}`\n"
        f"• *Fallback Model:* `{fallback_model or 'N/A'}`\n"
        f"• *Cache Entries:* `{cache_size}`\n\n"
        "📈 *Activity Counts*\n"
        f"• *Unique Users:* `{unique_users_count}`\n"
        f"• *Total Requests:* `{_STATS['total_requests']}`\n"
        f"• *Cache Hits:* `{_STATS['cache_hits']}`\n"
        f"• *API Calls:* `{_STATS['api_calls']}`\n"
        f"• *Errors:* `{_STATS['errors']}`\n"
        f"• *Modes:* `{modes_text}`\n\n"
        "🤖 *Responses by Model*\n"
        f"{models_text}"
    )
