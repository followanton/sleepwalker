"""
AI Citations · Prompt Generation  (ac_prompts.py)

Part of the AI Citations pipeline (ac_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Takes a serialized "Content View" (from ca_serializer.py) and uses an OpenAI
model (gpt-6-luna by default) to generate 5 natural-language prompts that a real user might type into an AI
assistant (ChatGPT, Perplexity, Gemini) when looking for information related
to the page's content.

Pipeline position:  Extract → Serialize → **Generate Prompts** → Query Engines
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

from sleepwalker.ca_serializer import limit_content_view
from sleepwalker.ca_utils import (
    MAX_RAW_RESPONSE_CHARS,
    build_i18n_language_only_prompt,
    call_llm_with_retry,
    parse_json_response,
)
from sleepwalker.env_settings import env_int, env_text
from sleepwalker.extractors.limits import clip
from sleepwalker.provider_clients import openai_client
from sleepwalker.redaction import provider_error_text

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
NUM_PROMPTS = 5
MAX_PROMPT_CHARS = 500  # AI Visibility refuses longer prompts
MAX_BRAND_CHARS = 200
MAX_TOKENS = 4000  # covers reasoning tokens as well as the JSON answer


def _get_model() -> str:
    return env_text("AC_PROMPT_MODEL", "gpt-6-luna")


def _get_timeout() -> int:
    return env_int("AC_PROMPT_TIMEOUT_SECONDS", 30)


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are an SEO and AI visibility strategist. Given a page's content summary
and the brand/company name, generate exactly {num} search prompts that a
real person would type into an AI assistant (like ChatGPT, Perplexity, or
Gemini) when looking for products, services, or information related to what
this page offers.

Rules:
- Generate exactly {num} prompts: no more, no fewer.
- Prompts should be natural language questions or requests, NOT keyword strings.
- Vary the intent: mix informational, navigational, and transactional queries.
- Do NOT include the brand name in the prompts.
- Do NOT use placeholder references like "this brand", "this store", "this company",
  "the brand", "the store", "the company", etc. Prompts must work as standalone
  generic queries with no reference to any specific brand.
- Make prompts categorical/generic and industry related so they test organic
  visibility - for example "What are the best luxury clothing brands?" not
  "What does this brand sell?"
- Make prompts specific to the page's industry and offering.
- Each prompt should be 5-20 words.

Return ONLY a valid JSON object (no markdown fences, no commentary):
{{
  "prompts": [
    "prompt text 1",
    "prompt text 2",
    "prompt text 3",
    "prompt text 4",
    "prompt text 5"
  ]
}}
"""


def _i18n_sys_prompt(language: Optional[str]) -> str:
    """Prepend language-only i18n to the prompt generation system prompt."""
    base = _SYSTEM_PROMPT.format(num=NUM_PROMPTS)
    prefix = build_i18n_language_only_prompt(language)
    return f"{prefix}\n\n{base}" if prefix else base


def generate_prompts(
    content_view: str,
    brand_name: str,
    url: Optional[str] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate search prompts from page content using the configured OpenAI model.

    Args:
        content_view: Serialized Markdown from ca_serializer
        brand_name:   The brand/company name to track
        url:          The page URL (for context)

    Returns:
        Dict with keys: prompts (list[str]), model, tokens_used, error
    """
    api_key = os.getenv(OPENAI_API_KEY_ENV, "").strip()
    if not api_key:
        return _error_result(f"Missing {OPENAI_API_KEY_ENV}")

    if not content_view or len(content_view.strip()) < 20:
        return _error_result("Content view is empty or too short")
    content_view = limit_content_view(content_view)

    try:
        client = openai_client(api_key, _get_timeout())
    except ImportError:
        return _error_result("openai package not installed")

    model = _get_model()

    user_message = (
        f"Brand/Company: {clip(brand_name or '', MAX_BRAND_CHARS)}\n"
        f"Page URL: {url or 'N/A'}\n\n"
        f"Page content:\n{content_view}"
    )

    logger.info("Generating %d AI citation prompts (brand=%s, url=%s, model=%s)",
                NUM_PROMPTS, brand_name, url, model)
    t0 = time.monotonic()

    try:
        # Reasoning models such as gpt-6-luna reject max_tokens and any
        # non-default temperature; max_completion_tokens also covers their
        # reasoning tokens.
        response = call_llm_with_retry(
            lambda: client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": _i18n_sys_prompt(language)},
                    {"role": "user", "content": user_message},
                ],
                max_completion_tokens=MAX_TOKENS,
            ),
            label="AC prompt generation",
        )
    except Exception as exc:
        error = provider_error_text(exc)
        logger.error("Prompt generation failed: %s", error)
        return _error_result(f"OpenAI API error: {error}")

    elapsed = round(time.monotonic() - t0, 2)
    raw_content = response.choices[0].message.content or ""
    usage = response.usage
    tokens_used = usage.total_tokens if usage else 0

    parsed = parse_json_response(raw_content)
    if parsed is None:
        return _error_result("Failed to parse JSON from prompt generation response",
                             raw_response=raw_content)

    prompts = parsed.get("prompts", [])
    if not isinstance(prompts, list):
        return _error_result("Invalid prompts format in response")

    # Ensure all items are short strings and cap at NUM_PROMPTS
    prompts = [
        clip(p.strip(), MAX_PROMPT_CHARS) for p in prompts if isinstance(p, str) and p.strip()
    ]
    prompts = prompts[:NUM_PROMPTS]

    logger.info("Generated %d prompts in %.2fs", len(prompts), elapsed)

    return {
        "prompts": prompts,
        "model": model,
        "tokens_used": tokens_used,
        "elapsed_seconds": elapsed,
        "error": None,
    }


def _error_result(message: str, raw_response: Optional[str] = None) -> Dict[str, Any]:
    logger.warning("AC prompt generation error: %s", message)
    result: Dict[str, Any] = {
        "prompts": [],
        "model": _get_model(),
        "tokens_used": 0,
        "elapsed_seconds": 0,
        "error": message,
    }
    if raw_response is not None:
        result["raw_response"] = clip(raw_response, MAX_RAW_RESPONSE_CHARS)
    return result

