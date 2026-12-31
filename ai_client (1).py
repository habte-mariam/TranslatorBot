"""Async AI router: Groq -> Gemini -> OpenRouter, with cache and circuit breaker."""

import asyncio
import logging
import os
import re
import time
from collections import OrderedDict

import httpx

from config import resolve_target_lang
from guard import clean_output, problem
from prompts import build_messages

log = logging.getLogger("ai")
# httpx logs full URLs at INFO, which would expose the Telegram bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)

COOLDOWN = 60.0
CACHE_SIZE, CACHE_TTL = 500, 24 * 3600
SHORT_TEXT = 300  # characters

KEYS = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}

_client: httpx.AsyncClient | None = None
_cooldown: dict[str, float] = {}
_cache: OrderedDict = OrderedDict()
last_latency: tuple[str, float] | None = None


class AIUnavailable(Exception):
    pass


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0))
    return _client


async def close() -> None:
    if _client and not _client.is_closed:
        await _client.aclose()


def provider_order() -> list[str]:
    order = list(KEYS)
    preferred = _env("TRANSLATION_PROVIDER").lower()
    if preferred in order:
        order.remove(preferred)
        order.insert(0, preferred)
    return order


def configured() -> list[str]:
    return [p for p in provider_order() if _env(KEYS[p])]


def cooldowns() -> dict[str, int]:
    now = time.monotonic()
    return {p: int(t - now) + 1 for p, t in _cooldown.items() if t > now}


async def _call(provider: str, messages: list, limit: int, short: bool, amharic: bool):
    """Return (text, truncated)."""
    key = _env(KEYS[provider])
    if provider == "gemini":
        model = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")
        r = await _http().post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json={
                "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
                "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
                "generationConfig": {"maxOutputTokens": limit},
            },
        )
        r.raise_for_status()
        choice = r.json()["candidates"][0]
        parts = choice["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return text.strip(), choice.get("finishReason") == "MAX_TOKENS"

    body = {"messages": messages}
    if provider == "groq":
        url = "https://api.groq.com/openai/v1/chat/completions"
        body["model"] = (
            _env("GROQ_MODEL_FAST", "openai/gpt-oss-20b")
            if short and not amharic
            else _env("GROQ_MODEL_LARGE", "openai/gpt-oss-120b")
        )
    else:
        url = "https://openrouter.ai/api/v1/chat/completions"
        body["model"] = _env("OPENROUTER_MODEL", "openai/gpt-oss-120b")
    if "gpt-oss" in body["model"]:
        # Reasoning tokens count against the cap, so leave headroom for them.
        limit += 256
        if provider == "groq":
            body.update(reasoning_effort="low", include_reasoning=False)
        else:
            body["reasoning"] = {"effort": "low", "exclude": True}
    body["max_completion_tokens" if provider == "groq" else "max_tokens"] = limit

    r = await _http().post(url, headers={"Authorization": f"Bearer {key}"}, json=body)
    r.raise_for_status()
    choice = r.json()["choices"][0]
    text = (choice["message"].get("content") or "").strip()
    return text, choice.get("finish_reason") == "length"


async def generate(text: str, mode: str, language: str) -> str:
    global last_latency
    mode = mode.strip().lower()
    clean = (text or "").strip()
    if not clean:
        raise ValueError("Empty message")

    norm = re.sub(r"[ \t]+", " ", clean)
    if mode in ("chat", "explain"):  # case matters for grammar and names
        norm = norm.casefold()
    target = resolve_target_lang(clean, language) if mode == "translate" else language
    key = (mode, target, norm)

    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        _cache.move_to_end(key)
        return hit[1]

    messages = build_messages(clean, mode, language)
    short = len(clean) <= SHORT_TEXT
    amharic = (
        (mode == "translate" and target == "am")
        or mode in ("explain", "tutor")
        or re.search(r"[\u1200-\u139F]", clean) is not None
    )
    # A ceiling, not a target: generous so Ge'ez replies are not cut off.
    limit = max(1024, min(len(clean) * 3, 8192))

    available = configured()
    if not available:
        raise AIUnavailable("No AI provider key is configured")
    preferred = _env("TRANSLATION_PROVIDER").lower()
    if amharic and preferred not in available:
        available.sort(key=lambda p: p != "gemini")  # Gemini first for Amharic
    cooling = cooldowns()
    candidates = [p for p in available if p not in cooling] or available
    if len(candidates) == 1:
        candidates = candidates * 2  # one retry when there is no fallback

    for provider in candidates:
        if len(set(candidates)) == 1 and provider in cooldowns() and provider not in cooling:
            break  # do not hit a provider that just failed with 429 or timeout
        start = time.perf_counter()
        try:
            answer, truncated = await asyncio.wait_for(
                _call(provider, messages, limit, short, amharic),
                10 if short else 25,
            )
            answer = clean_output(answer, mode, clean)
            reason = "truncated" if truncated else problem(answer, clean, mode, target)
        except (httpx.TransportError, asyncio.TimeoutError) as exc:
            _cooldown[provider] = time.monotonic() + COOLDOWN
            reason = type(exc).__name__
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 429 or status >= 500:
                _cooldown[provider] = time.monotonic() + COOLDOWN
            reason = f"HTTP {status}"
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            reason = f"bad response ({type(exc).__name__})"
        elapsed = time.perf_counter() - start
        if reason:
            log.warning("%s rejected: %s after %.2fs", provider, reason, elapsed)
            continue
        last_latency = (provider, elapsed)
        log.info("%s ok in %.2fs", provider, elapsed)
        _cache[key] = (time.monotonic() + CACHE_TTL, answer)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
        return answer

    raise AIUnavailable("All AI providers failed")
