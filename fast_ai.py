import os
import time
import logging
import requests

logger = logging.getLogger(__name__)

# Reuse TCP/TLS connections across requests (saves ~200-500ms per message)
_SESSION = requests.Session()

# Cooldown tracker: provider_name -> unix timestamp when it can be retried
_COOLDOWN_UNTIL: dict[str, float] = {}
_COOLDOWN_SECONDS = 60

# Tight per-provider timeouts (connect, read) in seconds
_TIMEOUTS = {
    "groq": (3, 7),
    "gemini": (3, 9),
    "openrouter": (3, 10),
}


def _in_cooldown(provider: str) -> bool:
    return time.monotonic() < _COOLDOWN_UNTIL.get(provider, 0.0)


def _mark_failed(provider: str, err: Exception) -> None:
    _COOLDOWN_UNTIL[provider] = time.monotonic() + _COOLDOWN_SECONDS
    logger.warning("Provider %s failed (%s); skipping for %ds", provider, err, _COOLDOWN_SECONDS)


def _call_groq(messages: list[dict[str, str]]) -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")
    res = _SESSION.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 512,
        },
        timeout=_TIMEOUTS["groq"],
    )
    res.raise_for_status()
    return res.json()["choices"][0]["message"]["content"].strip()


def _call_openrouter(messages: list[dict[str, str]]) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    res = _SESSION.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"),
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 512,
        },
        timeout=_TIMEOUTS["openrouter"],
    )
    res.raise_for_status()
    return res.json()["choices"][0]["message"]["content"].strip()


def _call_gemini(messages: list[dict[str, str]]) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    system_text = messages[0]["content"]
    user_text = messages[1]["content"]
    res = _SESSION.post(
        url,
        params={"key": api_key},
        json={
            "systemInstruction": {"parts": [{"text": system_text}]},
            "contents": [{"parts": [{"text": user_text}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 512},
        },
        timeout=_TIMEOUTS["gemini"],
    )
    res.raise_for_status()
    return res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()


_PROVIDERS = [
    ("groq", _call_groq),
    ("gemini", _call_gemini),
    ("openrouter", _call_openrouter),
]


def generate_fast_reply(messages: list[dict[str, str]]) -> tuple[str, str]:
    """Return (reply_text, provider_used) using fast-first fallback + cooldown."""
    last_error: Exception | None = None

    # Pass 1: try only healthy providers not in cooldown
    for name, fn in _PROVIDERS:
        if _in_cooldown(name):
            continue
        try:
            text = fn(messages)
            if text:
                return text, name
        except Exception as err:
            last_error = err
            _mark_failed(name, err)

    # Pass 2: if every provider was in cooldown, try once as a last resort
    for name, fn in _PROVIDERS:
        if not _in_cooldown(name):
            continue
        try:
            text = fn(messages)
            if text:
                _COOLDOWN_UNTIL.pop(name, None)
                return text, name
        except Exception as err:
            last_error = err

    raise RuntimeError(f"All AI providers failed. Last error: {last_error}")
