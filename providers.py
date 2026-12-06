import asyncio
import logging
from collections import OrderedDict

import requests

from config import (
    API_TIMEOUT,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MAX_CACHE_SIZE,
    OPENAI_API_KEY,
    OPENAI_MODEL,
    TRANSLATION_PROVIDER,
    resolve_target_lang,
)
from prompts import build_prompt

logger = logging.getLogger("LanguageAssistant.Providers")

cache: OrderedDict[tuple, str] = OrderedDict()


def cache_get(key: tuple) -> str | None:
    if key not in cache:
        return None
    cache.move_to_end(key)
    return cache[key]


def cache_set(key: tuple, value: str) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > MAX_CACHE_SIZE:
        cache.popitem(last=False)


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
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a professional bilingual language assistant. "
                    "Follow instructions accurately with clean formatting."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }

    response = requests.post(url, headers=headers, json=payload, timeout=API_TIMEOUT)
    response.raise_for_status()

    data = response.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no result")

    result = (choices[0].get("message", {}).get("content", "") or "").strip()
    if not result:
        raise RuntimeError("Empty OpenAI response")

    return result


def translate_with_gemini(prompt: str) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini API key missing")

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )
    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1},
    }

    response = requests.post(url, headers=headers, json=payload, timeout=API_TIMEOUT)
    response.raise_for_status()

    data = response.json()
    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError("Gemini returned no result")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    result = "".join(part.get("text", "") for part in parts).strip()
    if not result:
        raise RuntimeError("Empty Gemini response")

    return result


def generate_ai_response(prompt: str) -> str:
    providers: list[str] = []

    if TRANSLATION_PROVIDER == "openai":
        providers = ["openai"]
    elif TRANSLATION_PROVIDER == "gemini":
        providers = ["gemini"]
    else:
        if OPENAI_API_KEY:
            providers.append("openai")
        if GEMINI_API_KEY:
            providers.append("gemini")

    errors: list[str] = []

    for provider in providers:
        try:
            logger.info("Using AI provider: %s", provider)
            if provider == "openai":
                return translate_with_openai(prompt)
            if provider == "gemini":
                return translate_with_gemini(prompt)

        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            logger.warning("%s HTTP error: %s", provider, status)
            if status in (400, 401, 403, 404):
                raise RuntimeError(
                    f"{provider} request failed with HTTP {status}. Check GEMINI_MODEL / API key."
                ) from error
            errors.append(provider)

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            logger.warning("%s network error: %s", provider, type(error).__name__)
            errors.append(provider)

        except Exception:
            logger.exception("%s provider failed", provider)
            errors.append(provider)

    raise RuntimeError("All configured AI providers failed: " + ", ".join(errors))


async def process_text(text: str, mode: str, language: str) -> str:
    target = resolve_target_lang(text, language) if mode == "translate" else language
    key = (mode, target, text.strip())

    if mode == "translate":
        cached = cache_get(key)
        if cached is not None:
            return cached

    prompt = build_prompt(text, mode, language)
    result = await asyncio.to_thread(generate_ai_response, prompt)

    if mode == "translate":
        cache_set(key, result)

    return result
