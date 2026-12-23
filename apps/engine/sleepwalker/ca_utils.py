"""
Content Analysis · Shared Utilities  (ca_utils.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Helpers shared across ca_trends.py, ca_scoring.py, and ac_query.py.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from typing import Any, Callable, Dict, Optional, TypeVar

from sleepwalker.redaction import provider_error_text

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# i18n / Market Context
# ---------------------------------------------------------------------------

# Supported languages (ISO 639-1): 31 languages
LANGUAGE_NAMES: Dict[str, str] = {
    # Western Europe
    "en": "English",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    # Nordic
    "sv": "Swedish",
    "da": "Danish",
    "no": "Norwegian",
    "fi": "Finnish",
    # Central/Eastern Europe
    "et": "Estonian",
    "pl": "Polish",
    "cs": "Czech",
    "hu": "Hungarian",
    "ro": "Romanian",
    "uk": "Ukrainian",
    "ru": "Russian",
    "bg": "Bulgarian",
    "hr": "Croatian",
    # Mediterranean
    "el": "Greek",
    "tr": "Turkish",
    # Asia-Pacific
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "th": "Thai",
    "vi": "Vietnamese",
    "id": "Indonesian",
    # Middle East
    "ar": "Arabic",
    "he": "Hebrew",
    # South Asia
    "hi": "Hindi",
}

# Supported countries (ISO 3166-1 alpha-2): 66 markets
COUNTRY_NAMES: Dict[str, str] = {
    # North America
    "US": "United States",
    "CA": "Canada",
    # Western Europe
    "GB": "United Kingdom",
    "DE": "Germany",
    "FR": "France",
    "NL": "Netherlands",
    "BE": "Belgium",
    "AT": "Austria",
    "CH": "Switzerland",
    "IE": "Ireland",
    "LU": "Luxembourg",
    # Southern Europe
    "ES": "Spain",
    "PT": "Portugal",
    "IT": "Italy",
    "GR": "Greece",
    "CY": "Cyprus",
    # Nordic
    "SE": "Sweden",
    "DK": "Denmark",
    "NO": "Norway",
    "FI": "Finland",
    "IS": "Iceland",
    # Central/Eastern Europe
    "PL": "Poland",
    "CZ": "Czechia",
    "HU": "Hungary",
    "RO": "Romania",
    "BG": "Bulgaria",
    "HR": "Croatia",
    "SI": "Slovenia",
    "SK": "Slovakia",
    "EE": "Estonia",
    "LV": "Latvia",
    "LT": "Lithuania",
    "RS": "Serbia",
    "UA": "Ukraine",
    "RU": "Russia",
    # Turkey
    "TR": "Turkey",
    # Middle East
    "IL": "Israel",
    "AE": "United Arab Emirates",
    "SA": "Saudi Arabia",
    "QA": "Qatar",
    "KW": "Kuwait",
    "BH": "Bahrain",
    "JO": "Jordan",
    "EG": "Egypt",
    # Asia-Pacific
    "JP": "Japan",
    "KR": "South Korea",
    "CN": "China",
    "TW": "Taiwan",
    "HK": "Hong Kong",
    "SG": "Singapore",
    "MY": "Malaysia",
    "TH": "Thailand",
    "VN": "Vietnam",
    "ID": "Indonesia",
    "PH": "Philippines",
    "IN": "India",
    "AU": "Australia",
    "NZ": "New Zealand",
    # Latin America
    "MX": "Mexico",
    "BR": "Brazil",
    "AR": "Argentina",
    "CL": "Chile",
    "CO": "Colombia",
    # Africa
    "ZA": "South Africa",
    "NG": "Nigeria",
    "MA": "Morocco",
}


_LANGUAGE_CODE_RE = re.compile(r"[a-z]{2,3}(-[a-z0-9]{2,8}){0,2}")
_COUNTRY_CODE_RE = re.compile(r"[A-Z]{2}")


def known_language(language: Optional[str]) -> Optional[str]:
    """The code for a language, such as "nl" or "pt-br", or None for anything else.

    The names above are understood too, because agents often send them.
    """
    text = str(language or "").strip().lower().replace("_", "-")
    if _LANGUAGE_CODE_RE.fullmatch(text):
        return text
    return next((code for code, name in LANGUAGE_NAMES.items() if name.lower() == text), None)


def known_country(country: Optional[str]) -> Optional[str]:
    """The two-letter code for a country code or name, or None for anything else."""
    text = str(country or "").strip().upper()
    if _COUNTRY_CODE_RE.fullmatch(text):
        return text
    return next((code for code, name in COUNTRY_NAMES.items() if name.upper() == text), None)


def language_code(language: Optional[str]) -> str:
    """The code for a language, or "en".

    The language becomes part of paid prompts, so free text never passes.
    """
    return known_language(language) or "en"


def country_code(country: Optional[str]) -> str:
    """The two-letter code for a country, or "US"."""
    return known_country(country) or "US"


def build_i18n_system_prompt(
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Optional[str]:
    """Build an i18n-aware system prompt prefix for LLM queries (AC flow).

    Used for AI Citations queries where we want market context and language steering
    without the explicit "do not include other countries" instruction.

    Args:
        language: ISO 639-1 code (e.g., "en", "nl", "de"). Defaults to "en".
        country:  ISO 3166-1 alpha-2 code (e.g., "US", "NL", "DE"). Defaults to "US".

    Returns:
        System prompt string instructing the LLM on language and market context,
        or None if both are default (en/US) to avoid unnecessary prompting.
    """
    lang = language_code(language)
    ctry = country_code(country)

    # Skip if default English/US: no special context needed
    if lang == "en" and ctry == "US":
        return None

    lang_name = LANGUAGE_NAMES.get(lang, lang.capitalize())
    country_name = COUNTRY_NAMES.get(ctry, ctry)

    return (
        f"You are assisting a user in {country_name}. "
        f"Respond in {lang_name}. "
        f"Prioritize sources and context relevant to the {country_name} market."
    )


def build_i18n_system_prompt_ci(
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Optional[str]:
    """Build an i18n-aware system prompt prefix for CI (Content Intelligence) queries.

    This function keeps two prompt sections explicitly separate:
    - ``MARKET CONTEXT``: which geographic market to focus research on
    - ``OUTPUT LANGUAGE``: what language to write the response in

    This prevents the LLM from confusing "respond in Japanese" with
    "include Japan-related recommendations" when the market is Netherlands.

    Args:
        language: ISO 639-1 code (e.g., "en", "nl", "de"). Defaults to "en".
        country:  ISO 3166-1 alpha-2 code (e.g., "US", "NL", "DE"). Defaults to "US".

    Returns:
        System prompt string with explicit market + language separation,
        or None if both are default (en/US) to avoid unnecessary prompting.
    """
    lang = language_code(language)
    ctry = country_code(country)

    # Skip if default English/US: no special context needed
    if lang == "en" and ctry == "US":
        return None

    lang_name = LANGUAGE_NAMES.get(lang, lang.capitalize())
    country_name = COUNTRY_NAMES.get(ctry, ctry)

    # Build explicit, separated instructions
    parts = []

    # MARKET CONTEXT section: always explicit about geographic focus
    parts.append(
        f"MARKET CONTEXT: Your analysis must focus on the {country_name} market. "
        f"All trend research, industry analysis, and recommendations must be relevant "
        f"to {country_name}. Do NOT include recommendations for other countries "
        f"(shipping to other regions, gyms in other countries, etc.) unless they are "
        f"specifically relevant to the {country_name} market."
    )

    # OUTPUT LANGUAGE section: explicit that this is only for translation
    if lang != "en":
        parts.append(
            f"OUTPUT LANGUAGE: Write your response in {lang_name}. "
            f"This is for translation purposes only; it does NOT change the market focus. "
            f"The market remains {country_name} regardless of the output language."
        )

    return "\n\n".join(parts)


def build_i18n_language_only_prompt(
    language: Optional[str] = None,
) -> Optional[str]:
    """Build a language-only system prompt prefix (no market/country context).

    Used for output-generating stages (prompts, satisfaction, recommendations)
    where we want the LLM to respond in the user's chosen language but not
    inject market context that could interfere with content analysis heuristics.

    Args:
        language: ISO 639-1 code (e.g., "en", "nl", "ja"). Defaults to "en".

    Returns:
        System prompt string instructing the LLM to respond in the given language,
        or None if English (default) to avoid unnecessary prompting.
    """
    lang = language_code(language)
    if lang == "en":
        return None

    lang_name = LANGUAGE_NAMES.get(lang, lang.capitalize())
    return (
        f"IMPORTANT: You MUST respond in {lang_name}. "
        f"All output text (recommendations, descriptions, explanations) must be written in {lang_name}, "
        f"regardless of the language of the input content or page being analyzed."
    )


T = TypeVar("T")

# An answer that could not be read is kept for debugging, up to this length.
MAX_RAW_RESPONSE_CHARS = 2_000


def parse_json_response(raw: str) -> Optional[Dict[str, Any]]:
    """Extract a JSON object from an LLM response, tolerating markdown fences.

    Handles common LLM output quirks:
    - ```json ... ``` code fences
    - Leading/trailing conversational text around the JSON
    - Whitespace variations

    Returns the parsed dict, or None if no valid JSON object is found.
    """
    text = raw.strip()

    # Strip ```json ... ``` fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        # Remove first line (```json) and last line (```)
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)

    # Find first { and last }
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        logger.warning("No JSON object found in LLM response")
        return None

    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        logger.warning("JSON parse error in LLM response: %s", e)
        return None



# ---------------------------------------------------------------------------
# Retry logic for transient API failures
# ---------------------------------------------------------------------------

# Max additional attempts after the first failure (so 1 + MAX_RETRIES total).
# Provider 5xx errors are often per-request rather than a sustained outage:
# in our runs, Gemini's 504 DEADLINE_EXCEEDED errors came interleaved with
# successes minute by minute, which is exactly what one retry rescues. During
# a sustained outage the retry costs one extra call and a few seconds per
# already-failed probe, which the parallel fan-out absorbs. Per-call timeouts
# (45s on Gemini; default on the OpenAI-compatible clients) still bound
# worst-case latency. Sustained provider outages need cross-provider
# fallback rather than more retries.
MAX_RETRIES = 1

# Base delay in seconds (doubled each retry, plus jitter). 3s rather than 1s
# so the retry lands outside the short spike that failed the first attempt:
# a retry one second later mostly failed again in our runs.
_BASE_DELAY = 3.0


def _is_retryable(exc: BaseException) -> bool:
    """Decide whether an exception from an LLM SDK warrants a retry.

    Retries on:
    - Rate limits (429)
    - Server errors (500, 502, 503, 504)
    - Timeouts and connection errors

    Does not retry on:
    - Auth failures (401, 403)
    - Bad request (400)
    - Any other client error
    """
    # openai raises specific exception types; check by class name so we
    # don't need to import openai/google-genai at module level.
    exc_name = type(exc).__name__

    # Connection / timeout errors (httpx or openai wrappers).
    # RemoteProtocolError / RemoteDisconnected cover the case where Google's
    # server accepts the connection then drops it mid-response under load,
    # as happens during 503 capacity bursts. Without these, the retry never
    # fires for that failure mode.
    if exc_name in ("ConnectError", "TimeoutException", "APITimeoutError",
                     "APIConnectionError", "Timeout", "ConnectTimeout",
                     "ReadTimeout", "RemoteProtocolError",
                     "RemoteDisconnected"):
        return True

    # google-genai raises ServerError for all 5xx; this class-based check is a
    # fallback in case .code is missing on a custom subclass.
    if exc_name == "ServerError":
        return True

    # OpenAI uses .status_code (int); google-genai's APIError uses .code (int).
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(exc, "code", None)
    if isinstance(status, int):
        return status in (429, 500, 502, 503, 504)

    return False


def call_llm_with_retry(
    fn: Callable[[], T],
    *,
    label: str = "LLM",
) -> T:
    """Call *fn* up to (1 + MAX_RETRIES) times, retrying on transient errors.

    Args:
        fn:    Zero-arg callable that makes the API call and returns the
               response object.
        label: Human-readable label for log messages (e.g. "Perplexity",
               "GPT-4o scoring").

    Returns:
        The return value of *fn* on success.

    Raises:
        The last exception if all attempts fail, or immediately if the
        error is non-retryable.
    """
    last_exc: BaseException | None = None

    for attempt in range(1 + MAX_RETRIES):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            error = provider_error_text(exc)

            if not _is_retryable(exc):
                logger.warning("%s call failed (non-retryable): %s", label, error)
                raise

            remaining = MAX_RETRIES - attempt
            if remaining <= 0:
                logger.warning(
                    "%s call failed after %d attempts: %s",
                    label, attempt + 1, error,
                )
                raise

            delay = _BASE_DELAY * (2 ** attempt) + random.uniform(0, 0.5)
            logger.warning(
                "%s call failed (attempt %d/%d, retrying in %.1fs): %s",
                label, attempt + 1, 1 + MAX_RETRIES, delay, error,
            )
            time.sleep(delay)

    # Should never reach here, but satisfy type checker
    raise last_exc  # type: ignore[misc]
