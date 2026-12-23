"""
Content Analysis · Recommendation Synthesis  (ca_recommendations.py)

Synthesizes final recommendations by combining:
- Trend-based gaps/recommendations from ca_scoring
- AI prompt gaps/actions from ca_prompt_satisfaction

Produces exactly 3 strong, actionable recommendations.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional

from sleepwalker.ca_labels import sanitize_short_label
from sleepwalker.ca_utils import call_llm_with_retry, parse_json_response, build_i18n_language_only_prompt
from sleepwalker.env_settings import env_int, env_text
from sleepwalker.provider_clients import openai_client
from sleepwalker.redaction import provider_error_text

logger = logging.getLogger(__name__)

OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
MAX_TOKENS = 1000


def _get_model() -> str:
    # Shares OPENAI_SCORING_MODEL with ca_scoring. gpt-5.4-mini is a
    # reasoning model and requires `max_completion_tokens` (not `max_tokens`).
    return env_text("OPENAI_SCORING_MODEL", "gpt-5.4-mini")


def _get_timeout() -> int:
    return env_int("OPENAI_SCORING_TIMEOUT_SECONDS", 45)


_SYSTEM_PROMPT = """\
You are a content strategist. You will receive:
1. Trend-based analysis with gaps and recommendations
2. AI prompt analysis showing what gaps exist for AI search visibility

Your task: Synthesize exactly 3 strong, actionable recommendations that address
the MOST impactful opportunities. Prioritize recommendations that would help
the page appear in AI-generated responses.

Rules:
- Output ONLY a JSON object with a single key "recommendations" containing an array of 3 objects.
- Each object must contain:
    - "label": 4-8 words for dashboard display. No repeated words.
    - "recommendation": the full actionable recommendation.
- STRUCTURE: each recommendation is exactly TWO short sentences:
    1) ACTION (~15-20 words): imperative, starts with a verb ("Add", "Include", "Replace").
       State WHAT to add and the key specifics: name the concrete items and the
       details that matter for THIS page's own topic, never examples from these
       instructions.
    2) WHY (~10-15 words): one tight beat. If the gap comes from AI prompt analysis,
       anchor the why to AI visibility ("so AI assistants can cite this page when users ask about X").
       If the gap comes from trend coverage, anchor it to user/buyer need
       ("so visitors can compare options without leaving the page").
- HARD LENGTH CAP: 45 words total per recommendation. Never exceed this.
- BAN long multi-clause justifications. Forbidden patterns include stacking outcomes
  ("increases the chance that the page is used as a source for questions about X and Y")
  and hedging chains that pile "so that … for questions about … and …" onto one sentence.
  One outcome, one beat, then stop.
- Specific and actionable (not generic). Focus on content changes, not technical SEO.
- Combine related gaps into a single recommendation.
- Prioritize AI visibility opportunities from prompt gaps.
- Write all output in the language specified by the language directive at the top of this prompt.
  Do NOT mirror the input content's language. Proper nouns (brand names, product names,
  technical acronyms) stay untranslated.

Example output (action + tight why, ≤45 words each):
{"recommendations": [
  {"label": "Add Comparison Table", "recommendation": "Add a comparison table of the top 5 options with key specs and ideal use cases. This lets AI assistants cite the page when users ask which option fits their need."},
  {"label": "Add Decision Guide", "recommendation": "Add a decision guide with 3-4 questions that map user needs to the right product. So visitors can pick confidently without leaving the page."},
  {"label": "Add Platform Updates", "recommendation": "Add a section on recent platform updates with concrete examples per use case. This signals freshness to AI models surfacing current information."}
]}
"""


def _i18n_system(language: Optional[str] = None) -> str:
    """Prepend language-only i18n to the recommendations system prompt."""
    prefix = build_i18n_language_only_prompt(language)
    return f"{prefix}\n\n{_SYSTEM_PROMPT}" if prefix else _SYSTEM_PROMPT


def _fallback_recommendation_items(scores: Dict[str, Any]) -> List[Dict[str, str]]:
    recommendations = scores.get("top_recommendations", [])
    labels = scores.get("top_recommendation_labels", [])
    items: List[Dict[str, str]] = []
    if not isinstance(recommendations, list):
        return items
    for idx, rec in enumerate(recommendations[:3]):
        recommendation = str(rec).strip()
        if not recommendation:
            continue
        raw_label = labels[idx] if isinstance(labels, list) and idx < len(labels) else None
        label = sanitize_short_label(raw_label) or ""
        items.append({"label": label, "recommendation": recommendation})
    return items


def _parse_recommendation_items(parsed: Any) -> List[Dict[str, str]]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("recommendations"), list):
        return []
    items: List[Dict[str, str]] = []
    for item in parsed["recommendations"][:3]:
        if isinstance(item, dict):
            recommendation = str(item.get("recommendation") or "").strip()
            label = sanitize_short_label(item.get("label")) or ""
        else:
            recommendation = str(item).strip()
            label = ""
        if recommendation:
            items.append({"label": label, "recommendation": recommendation})
    return items


def synthesize_recommendation_items(
    scores: Dict[str, Any],
    prompt_satisfaction: Optional[List[Dict[str, Any]]],
    url: Optional[str] = None,
    language: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    Synthesize 3 strong recommendations from scoring and prompt satisfaction data.

    Args:
        scores: Dict from score_content() containing trend_scores
        prompt_satisfaction: List from analyze_prompt_satisfaction()
        url: The page URL (for logging)

    Returns:
        List of up to 3 dicts with label and recommendation strings.
    """
    api_key = os.getenv(OPENAI_API_KEY_ENV, "").strip()
    if not api_key:
        logger.warning("Missing %s, falling back to trend recommendations", OPENAI_API_KEY_ENV)
        return _fallback_recommendation_items(scores)

    # Build context from trend scores
    trend_context = []
    for ts in scores.get("trend_scores", []):
        if ts.get("gap") or ts.get("recommendation"):
            trend_context.append(f"- Topic: {ts.get('topic', 'Unknown')}")
            if ts.get("gap"):
                trend_context.append(f"  Gap: {ts['gap']}")
            if ts.get("recommendation"):
                trend_context.append(f"  Suggestion: {ts['recommendation']}")

    # Build context from prompt satisfaction
    prompt_context = []
    for ps in (prompt_satisfaction or []):
        if ps.get("gap") or ps.get("action"):
            prompt_context.append(f"- Prompt: {ps.get('prompt', 'Unknown')}")
            if ps.get("gap"):
                prompt_context.append(f"  Gap: {ps['gap']}")
            if ps.get("action"):
                prompt_context.append(f"  Action: {ps['action']}")

    if not trend_context and not prompt_context:
        logger.info("No gaps found, returning original recommendations")
        return _fallback_recommendation_items(scores)

    user_message = f"""## Trend Analysis Gaps
{chr(10).join(trend_context) if trend_context else 'None'}

## AI Prompt Gaps (prioritize these for AI visibility)
{chr(10).join(prompt_context) if prompt_context else 'None'}

Synthesize exactly 3 recommendations."""

    try:
        client = openai_client(api_key, _get_timeout())
    except ImportError:
        logger.warning("openai not installed, returning original recommendations")
        return _fallback_recommendation_items(scores)

    model = _get_model()

    logger.info("Synthesizing recommendations (url=%s, model=%s)", url, model)
    t0 = time.monotonic()

    try:
        response = call_llm_with_retry(
            lambda: client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": _i18n_system(language)},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.3,
                max_completion_tokens=MAX_TOKENS,
            ),
            label="Recommendation synthesis",
        )
    except Exception as exc:
        logger.error("Recommendation synthesis failed: %s", provider_error_text(exc))
        return _fallback_recommendation_items(scores)

    elapsed = round(time.monotonic() - t0, 2)
    raw = response.choices[0].message.content or ""
    parsed = parse_json_response(raw)

    items = _parse_recommendation_items(parsed)
    if items:
        logger.info("Synthesized %d recommendations in %.2fs", len(items), elapsed)
        return items

    logger.warning("Failed to parse recommendations, falling back")
    return _fallback_recommendation_items(scores)


def synthesize_recommendations(
    scores: Dict[str, Any],
    prompt_satisfaction: Optional[List[Dict[str, Any]]],
    url: Optional[str] = None,
    language: Optional[str] = None,
) -> List[str]:
    """Backward-compatible wrapper returning only recommendation strings."""
    return [
        item["recommendation"]
        for item in synthesize_recommendation_items(scores, prompt_satisfaction, url=url, language=language)
    ]

