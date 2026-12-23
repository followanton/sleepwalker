"""
Content Analysis · Prompt Satisfaction  (ca_prompt_satisfaction.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Takes a serialized "Content View" and a list of AI prompts, then uses
Perplexity Sonar to analyze how well the page content could appear in
AI responses for each prompt. Identifies gaps and opportunities (no scoring).
The analysis is grounded in the page content only, so the Agent API call
runs without the web_search tool.

Pipeline position:  Extract → Serialize → Trends → Score → **Prompt Satisfaction**
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sleepwalker import perplexity_agent
from sleepwalker.ca_serializer import limit_content_view
from sleepwalker.ca_utils import (
    MAX_RAW_RESPONSE_CHARS,
    build_i18n_language_only_prompt,
    call_llm_with_retry,
    parse_json_response,
)
from sleepwalker.env_settings import env_int, env_text
from sleepwalker.extractors.limits import clip
from sleepwalker.provider_clients import perplexity_client
from sleepwalker.redaction import provider_error_text

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PERPLEXITY_API_KEY_ENV = "PERPLEXITY_API_KEY"
PERPLEXITY_MAX_TOKENS = 2000
MAX_PROMPTS = 5
MAX_PROMPT_CHARS = 500
# Longest text of each field in an answer. The recommendation prompt repeats them.
MAX_ANSWER_CHARS = 2_000


def _get_model() -> str:
    return env_text("PERPLEXITY_MODEL", "sonar")


def _get_timeout() -> int:
    return env_int("PERPLEXITY_TIMEOUT_SECONDS", 45)


_CITATION_RE = re.compile(r"\[(?:web:)?\d+\]")


def _strip_citations(text: str) -> str:
    """Remove citation markers like [1], [2][3], [web:4] and normalise whitespace."""
    text = _CITATION_RE.sub("", text)
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

def _build_system_prompt() -> str:
    now = datetime.now(timezone.utc)
    current_date = now.strftime("%B %Y")
    return f"""\
You are an AI visibility analyst. Given a page's content and a list of user prompts,
analyze whether this page's content could appear in AI responses for each prompt.

For each prompt, provide:
- **match_reason**: Why would an AI cite this page for this prompt? DO NOT start with "This page" or "The page". Write it as the connection between what the prompt asks and what the page offers, using the page's own topics and vocabulary, in the shape: "Covers <the exact topic the prompt asks about> including <specific things this page actually provides>".
- **gap**: What is missing or could be stronger in the page content to rank better for this prompt?
- **action**: What specific content change would improve the page's chance of being cited?

Rules:
- Analyze each prompt against the actual page content provided.
- Ground every match_reason, gap, and action in the provided page content only. Never copy wording from these instructions, and never mention industries or topics that do not appear on the page.
- Be specific and constructive; there is ALWAYS something that can be improved.
- NEVER say "Content adequately addresses this prompt" or similar dismissive responses.
- Even if the page covers the topic well, identify how it could be MORE comprehensive, authoritative, or up-to-date.
- Focus on content gaps, NOT technical SEO issues.
- match_reason should sound conversational and explain the CONNECTION between prompt and page, not describe the page.
- Keep gap descriptions concise (1-2 sentences) and specific.
- Keep action recommendations actionable (1 sentence).
- Current date: {current_date}

Return ONLY a valid JSON object (no markdown fences, no commentary):
{{
  "prompt_analysis": [
    {{
      "prompt": "<the prompt text>",
      "match_reason": "<why this page is relevant to this prompt>",
      "gap": "<what's missing or could be stronger>",
      "action": "<specific recommendation to improve>"
    }}
  ]
}}
"""


def _i18n_system(language: Optional[str] = None) -> str:
    """Prepend language-only i18n to the prompt satisfaction system prompt."""
    base = _build_system_prompt()
    prefix = build_i18n_language_only_prompt(language)
    return f"{prefix}\n\n{base}" if prefix else base


def analyze_prompt_satisfaction(
    content_view: str,
    prompts: List[str],
    url: Optional[str] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Analyze how well page content satisfies a list of AI prompts.

    Args:
        content_view: Serialized Markdown from ca_serializer
        prompts: List of AI search prompts to analyze
        url: The page URL (for context)

    Returns:
        Dict with keys: prompt_analysis (list), model, tokens_used, error
    """
    api_key = os.getenv(PERPLEXITY_API_KEY_ENV, "").strip()
    if not api_key:
        return _error_result(f"Missing {PERPLEXITY_API_KEY_ENV}")

    if not content_view or len(content_view.strip()) < 20:
        return _error_result("Content view is empty or too short")
    content_view = limit_content_view(content_view)

    if not prompts:
        return _error_result("No prompts provided for analysis")

    # Cap prompts at MAX_PROMPTS
    prompts = prompts[:MAX_PROMPTS]

    try:
        client = perplexity_client(api_key, _get_timeout())
    except ImportError:
        return _error_result("openai package not installed")

    model = _get_model()

    prompts_text = "\n".join(f"- {clip(str(p), MAX_PROMPT_CHARS)}" for p in prompts)
    user_message = (
        f"Page URL: {url or 'N/A'}\n\n"
        f"Prompts to analyze:\n{prompts_text}\n\n"
        f"Page content:\n{content_view}"
    )

    logger.info("Analyzing prompt satisfaction for %d prompts (url=%s)", len(prompts), url)
    t0 = time.monotonic()

    try:
        response = call_llm_with_retry(
            lambda: perplexity_agent.create_response(
                client,
                model=model,
                prompt=user_message,
                instructions=_i18n_system(language),
                web_search=False,
                max_output_tokens=PERPLEXITY_MAX_TOKENS,
                temperature=0.3,
            ),
            label="Prompt satisfaction analysis",
        )
    except Exception as exc:
        error = provider_error_text(exc)
        logger.error("Prompt satisfaction analysis failed: %s", error)
        return _error_result(f"Perplexity API error: {error}")

    elapsed = round(time.monotonic() - t0, 2)
    raw_content = perplexity_agent.response_text(response)
    tokens_used = perplexity_agent.total_tokens(response)

    parsed = parse_json_response(raw_content)
    if parsed is None:
        return _error_result("Failed to parse JSON", raw_response=raw_content)

    prompt_analysis = parsed.get("prompt_analysis", [])
    if not isinstance(prompt_analysis, list):
        return _error_result("Invalid prompt_analysis format")

    # Clean citation markers from text fields
    cleaned = []
    for item in prompt_analysis[:MAX_PROMPTS]:
        if isinstance(item, dict):
            cleaned.append({
                field: clip(_strip_citations(str(item.get(field, ""))), MAX_ANSWER_CHARS)
                for field in ("prompt", "match_reason", "gap", "action")
            })

    logger.info("Analyzed %d prompts in %.2fs", len(cleaned), elapsed)

    return {
        "prompt_analysis": cleaned,
        "model": model,
        "tokens_used": tokens_used,
        "elapsed_seconds": elapsed,
        "error": None,
    }


def _error_result(message: str, raw_response: Optional[str] = None) -> Dict[str, Any]:
    logger.warning("Prompt satisfaction error: %s", message)
    result: Dict[str, Any] = {
        "prompt_analysis": [],
        "model": _get_model(),
        "tokens_used": 0,
        "elapsed_seconds": 0,
        "error": message,
    }
    if raw_response is not None:
        result["raw_response"] = clip(raw_response, MAX_RAW_RESPONSE_CHARS)
    return result

