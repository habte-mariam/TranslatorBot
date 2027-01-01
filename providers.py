import asyncio
import logging
import time
from collections import OrderedDict

import requests

from admin import record_api_call, record_cache_hit, record_error
from config import (
    API_TIMEOUT,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    MAX_CACHE_SIZE,
    OPENAI_API_KEY,
    OPENAI_MODEL,
    TRANSLATION_PROVIDER,
    resolve_target_lang,
)
from guard import clean_output, problem
from prompts import build_prompt

logger = logging.getLogger("LanguageAssistant.Providers")

cache: OrderedDict[tuple, str] = OrderedDict()
_SESSION = requests.Session()
_MODEL_COOLDOWNS: dict[str, float] = {}
RATE_LIMIT_COOLDOWN_SECONDS = 60.0

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
AUTH_STATUS_CODES = {401, 403}


class ProviderAuthError(RuntimeError):
    """Configuration or credential problem that retrying or failing over will not fix."""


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


def get_cache_size() -> int:
    return len(cache)


def _is_on_cooldown(label: str) -> bool:
    return time.monotonic() < _MODEL_COOLDOWNS.get(label, 0.0)


def _mark_cooldown(label: str, seconds: float = RATE_LIMIT_COOLDOWN_SECONDS) -> None:
    _MODEL_COOLDOWNS[label] = time.monotonic() + seconds


def _get_gemini_models() -> list[str]:
    models: list[str] = []
    for model in (GEMINI_MODEL, GEMINI_FALLBACK_MODEL):
        clean_model = (model or "").strip()
        if clean_model and clean_model not in models:
            models.append(clean_model)
    return models


def _format_history(history) -> str:
    if not history:
        return ""
    turns = list(history)[-6:]
    lines: list[str] = []
    for entry in turns:
        if hasattr(entry, "original_text") and hasattr(entry, "result_text"):
            user_msg, bot_msg = entry.original_text, entry.result_text
        elif isinstance(entry, dict):
            user_msg = entry.get("original_text", "")
            bot_msg = entry.get("result_text", "")
        else:
            continue
        if user_msg or bot_msg:
            lines.append(f"User: {user_msg}\nAssistant: {bot_msg}")
    if not lines:
        return ""
    return "Recent conversation:\n" + "\n".join(lines) + "\n\n"


def _post_with_retry(
    url: str,
    headers: dict[str, str],
    payload: dict,
    timeout: float,
    label: str,
    max_retries: int = 0,
    retry_on_429: bool = True,
) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = _SESSION.post(url, headers=headers, json=payload, timeout=timeout)
            if response.status_code == 429 and not retry_on_429:
                return response
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                wait_seconds = 1.0 * (attempt + 1)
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
                wait_seconds = 1.0 * (attempt + 1)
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


def _describe_gemini_block(data: dict) -> str:
    """Explain why Gemini returned no usable candidate, if it says why."""
    feedback = data.get("promptFeedback") or {}
    block_reason = feedback.get("blockReason")
    if block_reason:
        return f"blocked by safety filter ({block_reason})"

    candidates = data.get("candidates") or []
    if candidates:
        finish_reason = candidates[0].get("finishReason")
        if finish_reason:
            return f"finish reason {finish_reason}"

    return "no candidates in response"


def translate_with_openai(prompt: str) -> str:
    if not OPENAI_API_KEY:
        raise ProviderAuthError("OpenAI API key missing")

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

    timeout = float(API_TIMEOUT)
    response = _post_with_retry(
        url,
        headers=headers,
        payload=payload,
        timeout=timeout,
        label=f"openai:{OPENAI_MODEL}",
        max_retries=0,
    )

    if response.status_code == 400 and "temperature" in response.text.lower():
        payload.pop("temperature", None)
        response = _post_with_retry(
            url,
            headers=headers,
            payload=payload,
            timeout=timeout,
            label=f"openai:{OPENAI_MODEL}",
            max_retries=0,
        )

    if response.status_code in AUTH_STATUS_CODES:
        raise ProviderAuthError(
            f"OpenAI request failed with HTTP {response.status_code}. Check OPENAI_API_KEY / model."
        )
    response.raise_for_status()

    data = response.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no result")

    result = (choices[0].get("message", {}).get("content", "") or "").strip()
    if not result:
        raise RuntimeError("Empty OpenAI response")

    record_api_call(f"openai:{OPENAI_MODEL}")
    return result


def _translate_openai_compatible(
    prompt: str,
    provider: str,
    api_key: str,
    model: str,
    url: str,
) -> str:
    if not api_key:
        raise ProviderAuthError(f"{provider} API key missing")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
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

    timeout = float(API_TIMEOUT)
    label = f"{provider.lower()}:{model}"
    response = _post_with_retry(
        url,
        headers=headers,
        payload=payload,
        timeout=timeout,
        label=label,
        max_retries=0,
    )

    if response.status_code in AUTH_STATUS_CODES:
        raise ProviderAuthError(
            f"{provider} request failed with HTTP {response.status_code}. "
            f"Check {provider.upper()}_API_KEY / model."
        )
    response.raise_for_status()

    data = response.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError(f"{provider} returned no result")

    result = (choices[0].get("message", {}).get("content", "") or "").strip()
    if not result:
        raise RuntimeError(f"Empty {provider} response")

    record_api_call(label)
    return result


def translate_with_groq(prompt: str) -> str:
    return _translate_openai_compatible(
        prompt=prompt,
        provider="Groq",
        api_key=GROQ_API_KEY,
        model=GROQ_MODEL,
        url="https://api.groq.com/openai/v1/chat/completions",
    )


def translate_with_openrouter(prompt: str) -> str:
    return _translate_openai_compatible(
        prompt=prompt,
        provider="OpenRouter",
        api_key=OPENROUTER_API_KEY,
        model=OPENROUTER_MODEL,
        url="https://openrouter.ai/api/v1/chat/completions",
    )


def translate_with_gemini(prompt: str, validator=None) -> str:
    if not GEMINI_API_KEY:
        raise ProviderAuthError("Gemini API key missing")

    models = _get_gemini_models()
    if not models:
        raise RuntimeError("No Gemini model configured")

    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
    }
    timeout = float(API_TIMEOUT)

    last_error: Exception | None = None
    active_models = [m for m in models if not _is_on_cooldown(f"gemini:{m}")] or models

    for idx, model_name in enumerate(active_models):
        has_fallback = idx < len(active_models) - 1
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
                max_retries=0,
                retry_on_429=not has_fallback,
            )

            if response.status_code in AUTH_STATUS_CODES:
                raise ProviderAuthError(
                    f"Gemini request failed with HTTP {response.status_code}. "
                    "Check GEMINI_API_KEY / request."
                )
            if response.status_code == 429:
                _mark_cooldown(f"gemini:{model_name}")
            response.raise_for_status()

            data = response.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(
                    f"Gemini ({model_name}) returned no result: {_describe_gemini_block(data)}"
                )

            parts = (candidates[0].get("content") or {}).get("parts") or []
            result = "".join(part.get("text", "") for part in parts).strip()
            if not result:
                raise RuntimeError(
                    f"Empty Gemini ({model_name}) response: {_describe_gemini_block(data)}"
                )

            if validator is not None:
                cleaned, issue = validator(result)
                if issue is not None:
                    logger.warning(
                        "Gemini model %s output rejected by guard (%s); not caching",
                        model_name,
                        issue,
                    )
                    raise RuntimeError(f"Gemini ({model_name}) output rejected: {issue}")
                result = cleaned

            record_api_call(f"gemini:{model_name}")
            return result

        except ProviderAuthError:
            raise

        except requests.exceptions.HTTPError as error:
            last_error = error
            logger.warning(
                "Gemini model %s failed with HTTP %s; trying next model if available...",
                model_name,
                error.response.status_code if error.response is not None else "unknown",
            )

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            last_error = error
            logger.warning(
                "Gemini model %s failed with %s; trying next model if available...",
                model_name,
                type(error).__name__,
            )

        except RuntimeError as error:
            last_error = error
            logger.warning("Gemini model %s: %s; trying next model if available...", model_name, error)

    if last_error is not None:
        raise last_error
    raise RuntimeError("All Gemini models failed")


def generate_ai_response(prompt: str, validator=None) -> str:
    providers: list[str] = []

    if TRANSLATION_PROVIDER == "openai":
        providers = ["openai"]
    elif TRANSLATION_PROVIDER == "gemini":
        providers = ["gemini"]
    elif TRANSLATION_PROVIDER == "groq":
        providers = ["groq"]
    elif TRANSLATION_PROVIDER == "openrouter":
        providers = ["openrouter"]
    else:
        if GEMINI_API_KEY:
            providers.append("gemini")
        if GROQ_API_KEY:
            providers.append("groq")
        if OPENROUTER_API_KEY:
            providers.append("openrouter")
        if OPENAI_API_KEY:
            providers.append("openai")

    if not providers:
        record_error()
        raise ProviderAuthError("No AI provider API key configured")

    errors: list[str] = []

    for provider in providers:
        try:
            logger.info("Using AI provider: %s", provider)
            if provider == "openai":
                result = translate_with_openai(prompt)
                if validator is not None:
                    cleaned, issue = validator(result)
                    if issue is not None:
                        logger.warning(
                            "OpenAI output rejected by guard (%s); not caching",
                            issue,
                        )
                        raise RuntimeError(f"OpenAI output rejected: {issue}")
                    return cleaned
                return result
            if provider == "gemini":
                return translate_with_gemini(prompt, validator=validator)
            if provider in ("groq", "openrouter"):
                result = (
                    translate_with_groq(prompt)
                    if provider == "groq"
                    else translate_with_openrouter(prompt)
                )
                if validator is not None:
                    cleaned, issue = validator(result)
                    if issue is not None:
                        logger.warning(
                            "%s output rejected by guard (%s); not caching",
                            provider,
                            issue,
                        )
                        raise RuntimeError(f"{provider} output rejected: {issue}")
                    return cleaned
                return result

        except ProviderAuthError as error:
            logger.warning("%s auth error: %s", provider, error)
            errors.append(f"{provider} (auth)")

        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            logger.warning("%s HTTP error: %s", provider, status)
            errors.append(f"{provider} (HTTP {status})")

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as error:
            logger.warning("%s network error: %s", provider, type(error).__name__)
            errors.append(f"{provider} (network)")

        except Exception as error:
            logger.exception("%s provider failed", provider)
            errors.append(f"{provider} ({type(error).__name__})")

    record_error()
    raise RuntimeError("All configured AI providers failed: " + ", ".join(errors))


async def process_text(text: str, mode: str, language: str, history=None) -> str:
    clean = text.strip()
    target = resolve_target_lang(clean, language) if mode == "translate" else ""

    key: tuple | None = None
    if mode == "translate":
        key = (mode, target, clean)
        cached = cache_get(key)
        if cached is not None:
            record_cache_hit()
            return cached

    prompt = build_prompt(clean, mode, language)
    if history and mode in ("chat", "tutor"):
        history_block = _format_history(history)
        if history_block:
            prompt = history_block + prompt

    def _validate(raw: str) -> tuple[str, str | None]:
        cleaned = clean_output(raw, mode, clean)
        return cleaned, problem(cleaned, clean, mode, target)

    result = await asyncio.to_thread(generate_ai_response, prompt, _validate)

    if key is not None and not problem(result, clean, mode, target):
        cache_set(key, result)

    return result
