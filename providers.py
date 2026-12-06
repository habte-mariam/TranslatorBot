import asyncio
import logging
import os
import time
from collections import OrderedDict

import requests

from admin import (
    record_api_call,
    record_cache_hit,
    record_error,
    record_request,
)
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

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
DEFAULT_GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"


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


def _get_gemini_models() -> list[str]:
    primary = (GEMINI_MODEL or "").strip()
    fallback = os.getenv("GEMINI_FALLBACK_MODEL", DEFAULT_GEMINI_FALLBACK_MODEL).strip()

    models: list[str] = []
    for model in (primary, fallback):
        if model and model not in models:
            models.append(model)
    return models


def get_status_snapshot() -> dict:
    models = _get_gemini_models()
    primary_model = models[0] if models else ""
    fallback_model = models[1] if len(models) > 1 else ""
    active_provider = (TRANSLATION_PROVIDER or "").strip().lower() or (
        "openai" if OPENAI_API_KEY else "gemini"
    )
    return {
        "provider": active_provider,
        "primary_model": primary_model,
        "fallback_model": fallback_model,
        "cache_size": len(cache),
    }


def _get_request_timeout() -> float:
    try:
        configured = float(API_TIMEOUT)
        if configured > 0:
            return min(configured, 30.0)
    except (TypeError, ValueError):
        pass
    return 25.0


def _post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict,
    timeout: float,
    label: str,
    max_retries: int = 1,
) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                wait_seconds = 0.8 * (attempt + 1)
                logger.warning(
                    "%s HTTP %s on attempt %d/%d; retrying in %.1fs...",
                    label,
                    response.status_code,
                    attempt + 1,
                    max_retries + 1,
                    wait_seconds,
                )
                time.sleep(wait_seconds)
                continue
            return response
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            last_error = error
            if attempt < max_retries:
                wait_seconds = 0.8 * (attempt + 1)
                logger.warning(
                    "%s %s on attempt %d/%d; retrying in %.1fs...",
                    label,
                    type(error).__name__,
                    attempt + 1,
                    max_retries + 1,
                    wait_seconds,
                )
                time.sleep(wait_seconds)
            else:
                raise
    raise RuntimeError(f"{label} request failed") from last_error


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

    response = _post_with_retry(
        url,
        headers=headers,
        payload=payload,
        timeout=_get_request_timeout(),
        label=f"openai:{OPENAI_MODEL}",
        max_retries=1,
    )
    response.raise_for_status()

    data = response.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no result")

    result = (choices[0].get("message", {}).get("content", "") or "").strip()
    if not result:
        raise RuntimeError("Empty OpenAI response")

    model_label = f"openai:{OPENAI_MODEL}"
    record_api_call(model_label)
    logger.info("Response served by %s", model_label)
    return result


def translate_with_gemini(prompt: str) -> str:
    if not GEMINI_API_KEY:
        raise RuntimeError("Gemini API key missing")

    models = _get_gemini_models()
    if not models:
        raise RuntimeError("No Gemini model configured")

    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.1},
    }
    timeout = _get_request_timeout()

    last_error: Exception | None = None

    for idx, model_name in enumerate(models):
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent"
        )
        try:
            if idx > 0:
                logger.info("Switching to fallback Gemini model: %s", model_name)

            response = _post_with_retry(
                url,
                headers=headers,
                payload=payload,
                timeout=timeout,
                label=f"gemini:{model_name}",
                max_retries=1,
            )
            response.raise_for_status()

            data = response.json()
            candidates = data.get("candidates", [])
            if not candidates:
                raise RuntimeError(f"Gemini ({model_name}) returned no result")

            parts = (candidates[0].get("content") or {}).get("parts") or []
            result = "".join(part.get("text", "") for part in parts).strip()
            if not result:
                raise RuntimeError(f"Empty Gemini ({model_name}) response")

            model_label = f"gemini:{model_name}"
            record_api_call(model_label)
            logger.info("Response served by %s", model_label)
            return result

        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            last_error = error
            if status in (400, 401, 403):
                raise RuntimeError(
                    f"gemini request failed with HTTP {status}. Check GEMINI_API_KEY / request."
                ) from error
            logger.warning(
                "Gemini model %s failed with HTTP %s; trying next model if available...",
                model_name,
                status,
            )

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            last_error = error
            logger.warning(
                "Gemini model %s failed with %s; trying next model if available...",
                model_name,
                type(error).__name__,
            )

    if last_error is not None:
        raise last_error
    raise RuntimeError("All Gemini models failed")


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
            if status in (400, 401, 403):
                raise RuntimeError(
                    f"{provider} request failed with HTTP {status}. Check API key/config."
                ) from error
            errors.append(provider)

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            logger.warning("%s network error: %s", provider, type(error).__name__)
            errors.append(provider)

        except Exception:
            logger.exception("%s provider failed", provider)
            errors.append(provider)

    raise RuntimeError("All configured AI providers failed: " + ", ".join(errors))


async def process_text(text: str, mode: str, language: str, user_id: int | None = None) -> str:
    record_request(mode, user_id=user_id)
    target = resolve_target_lang(text, language) if mode == "translate" else language
    key = (mode, target, text.strip())

    if mode == "translate":
        cached = cache_get(key)
        if cached is not None:
            record_cache_hit()
            return cached

    try:
        prompt = build_prompt(text, mode, language)
        result = await asyncio.to_thread(generate_ai_response, prompt)
    except Exception:
        record_error()
        raise

    if mode == "translate":
        cache_set(key, result)

    return result
