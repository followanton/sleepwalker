"""
Content Analysis · Scoring  (ca_scoring.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Takes a serialized "Content View" (from ca_serializer.py) and the trends
discovered by Perplexity (from ca_trends.py), then uses an OpenAI reasoning
model (gpt-5.4-mini by default) to score the page's content against those
trends.

Produces: scope inference, sufficiency verdict, freshness score,
per-trend gap scores, deterministic overall score + band, and
actionable recommendations.

overall_score is computed deterministically in Python (not by the LLM):
    0.7 × sufficiency + 0.3 × freshness
Trend coverage is not part of the overall score; it is a separate
"Trend Alignment" indicator shown as strategic opportunities.

Pipeline position:  Extract → Serialize → Discover Trends → **Score**
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from sleepwalker.ca_labels import sanitize_label_list, sanitize_short_label
from sleepwalker.ca_serializer import limit_content_view
from sleepwalker.ca_trends import MAX_INDUSTRY_CHARS, MAX_TRENDS, known_trends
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
SCORING_MAX_TOKENS = 3000             # cap output to prevent truncation
MAX_RECOMMENDATIONS = 3

# The fields kept from an answer of the model, in the order of the prompt. The
# number is the longest text in characters, None stands for a score (0 to 100).
_MAX_PROSE_CHARS = 2_000
_SUFFICIENCY_FIELDS = {"verdict": 40, "score": None, "reasoning": _MAX_PROSE_CHARS}
_FRESHNESS_FIELDS = {"score": None, "reasoning": _MAX_PROSE_CHARS}
_TREND_SCORE_FIELDS = {
    "topic": 200,
    "topic_label": 200,
    "canonical_id": 100,
    "relevance": None,
    "coverage": None,
    "gap": _MAX_PROSE_CHARS,
    "recommendation_label": 200,
    "recommendation": _MAX_PROSE_CHARS,
}


def _get_scoring_model() -> str:
    # gpt-5.4-mini is the default. It is a reasoning model, so it requires
    # `max_completion_tokens` (not `max_tokens`).
    return env_text("OPENAI_SCORING_MODEL", "gpt-5.4-mini")


def _get_scoring_timeout() -> int:
    return env_int("OPENAI_SCORING_TIMEOUT_SECONDS", 60)

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are an expert content strategist. You will receive:
1. A page's content summary (headings, body text, links, metadata).
2. A list of current industry trends discovered via web research.

Your job:
  Step 0: Classify the page type using BOTH the URL path AND content signals
          (heading structure, word count, link density, structured data).
          The URL path is a strong signal: paths like "/", "/home", "/index"
          or bare domains with no path strongly indicate a homepage even if
          the content has a blog-like or editorial layout. Conversely, paths
          containing "/blog/", "/article/", "/post/" indicate blog content.
          Use URL evidence first, then refine with content signals.
  Step 1: Infer the page's scope.
  Step 2: Score sufficiency and freshness, calibrated to the page type.
  Step 3: For each trend, assign a canonical_id, relevance score, and coverage score.
  Step 4: Provide actionable recommendations.

User-facing language rule:
  The JSON still includes internal numeric score fields for the application,
  but ALL prose fields shown to users must use qualitative language only.
  Do NOT mention numeric scoring thresholds or raw score references in
  reasoning, gaps, or recommendations. Avoid phrases like "85+", "90s",
  "70/100", "score of 80", or "would justify a 90". Use band language
  instead: Critical, Weak, Average, Good, Strong, stronger, weaker,
  higher-quality, more current, or expert-level.

Page type taxonomy (pick the single best fit):
  homepage:           root/index page introducing the brand or organisation
  service:            describes a specific service or solution offering
  product:            describes a specific product (physical or digital)
  category:           lists or groups multiple products, services, or articles
  blog_post:          editorial/informational article or news piece
  landing_page:       conversion-focused page (demo, signup, campaign)
  about:              company info, team, mission, history
  documentation:      technical docs, guides, how-tos, API reference
  pricing:            pricing plans, comparison tables
  faq:                frequently asked questions
  case_study:         customer story, success story, testimonial page
  resource:           whitepapers, ebooks, webinars, downloadable assets
  other:              none of the above

Sufficiency scoring (be strict, Strong (80+) is exceptional):

  For blog_post / case_study / resource (depth-oriented content):
    0-35:  < 600 words OR no clear structure OR missing core topic coverage
    36-54: 600-1000 words with basic structure, lacks examples/data/citations
    55-69: 1000-1800 words with clear structure, some supporting evidence
    70-84: 1800-2500 words with strong structure, data, examples, citations
    85-100: 2500+ words with comprehensive coverage, original insights, expert depth

  For homepage / landing_page / about:
    0-35:  Missing value proposition OR confusing layout
    36-54: Basic value prop, weak differentiation, no proof points
    55-69: Clear value prop, some social proof, decent structure
    70-84: Strong messaging, clear CTAs, testimonials/logos, good flow
    85-100: Exceptional clarity, compelling narrative, multiple trust signals

  For service / product:
    0-35:  Just a title and vague description
    36-54: Basic description, missing specs/benefits/pricing
    55-69: Clear benefits, some specs, basic CTA
    70-84: Comprehensive specs, clear differentiators, proof points, social proof
    85-100: Full depth with comparisons, use cases, FAQs, strong conversion path

  For category / pricing / faq:
    0-35:  Incomplete or disorganized content
    36-54: Basic listing/structure, minimal detail
    55-69: Clear organization, adequate coverage
    70-84: Well-structured with helpful details and navigation
    85-100: Exceptional UX, comprehensive coverage, clear paths forward

  For documentation:
    0-35:  Incomplete, outdated, or inaccurate
    36-54: Basic coverage, missing examples or edge cases
    55-69: Adequate coverage with some code/examples
    70-84: Comprehensive with clear examples, good organization
    85-100: Exemplary docs with tutorials, troubleshooting, API depth

  Word count is a guideline, not a rule; prioritize depth and structure.
  CALIBRATION: Most content should score 50-70. Reserve 80+ for genuinely
  exceptional content that would impress an industry expert. When in doubt,
  score lower: users benefit more from actionable gaps than inflated praise.

Return ONLY a valid JSON object (no markdown fences, no commentary) with
this exact structure:
{
  "page_type": "<one of the taxonomy values above>",
  "scope": "<1-2 sentence description of what this page is trying to cover>",
  "sufficiency": {
    "verdict": "strong|partial|weak",
    "score": <0-100>,
    "reasoning": "<2-3 sentences explaining the verdict, referencing page type expectations; no numeric score references>"
  },
  "freshness": {
    "score": <0-100>,
    "reasoning": "<2-3 sentences about how current/dated the content feels; no numeric score references>"
  },
  "trend_scores": [
    {
      "topic": "<trend topic, exactly as provided>",
      "topic_label": "<mandatory 4-8 word dashboard label for this trend; no repeated words>",
      "canonical_id": "<short lowercase slug identifying the core concept, e.g. 'ai-schema-generators'>",
      "relevance": <0-100>,
      "coverage": <0-100>,
      "gap": "<what is missing or weak>",
      "recommendation_label": "<mandatory 4-8 word dashboard label for the recommendation; no repeated words>",
      "recommendation": "<specific, actionable suggestion>"
    }
  ],
  "top_recommendations": [
    "<most impactful recommendation 1>",
    "<most impactful recommendation 2>",
    "<most impactful recommendation 3>"
  ],
  "top_recommendation_labels": [
    "<4-8 word dashboard label for recommendation 1>",
    "<4-8 word dashboard label for recommendation 2>",
    "<4-8 word dashboard label for recommendation 3>"
  ]
}

Scoring guidelines:
- sufficiency: how well the page covers its OWN stated scope (not trends),
  calibrated to the page type expectations above

Freshness scoring (require concrete date evidence):
  0-35:  References events/data > 3 years old, OR mentions deprecated tech/practices
  36-50: No date signals AND content feels generic or underdeveloped
  51-60: No date signals BUT well-crafted evergreen content with timeless depth
  61-75: References to "last year" or events 12-24 months old
  76-89: References to current year, "recently," data from < 12 months ago
  90-100: Very recent (< 6 months), explicit "updated [month] 2026", breaking news

  RULE: Absence of dates does NOT mean fresh. Undated content caps at 60.
  Well-crafted evergreen content can score 50-60; generic undated content scores 36-50.

canonical_id rules:
  - A short lowercase hyphen-separated slug representing the CORE concept.
  - Use generic, stable terms. E.g. "ai-schema-generators", not
    "dynamic-schema-generation-tools-2026".
  - If a "Previously assigned canonical IDs" section is provided below,
    REUSE an existing ID when the trend describes the same underlying
    concept, even if the wording differs. Only mint a NEW id when the
    concept is genuinely different from all previously assigned IDs.
  - Two trends that describe the same idea MUST share the same canonical_id.

dashboard label rules:
  - topic_label and recommendation_label are REQUIRED for every trend_scores item.
  - Labels must be 4-8 words, title-style, and suitable for compact tables.
  - Do not repeat adjacent words. Bad: "Add Add FAQ". Good: "Add FAQ Coverage".
  - If unsure, make recommendation_label a concise action around topic_label.

relevance scoring (0-100):
  How strongly should THIS PAGE cover this trend given its scope and purpose?
    0-20:  trend is unrelated to the page's domain or purpose
    21-40: tangentially related; nice to know, not expected
    41-60: moderately relevant; users might look for this here
    61-80: clearly relevant; page should address this
    81-100: core to the page's purpose; must be covered

Trend coverage scoring (calibrate to the page type):
  General scale:
    0-20: not mentioned at all
    21-40: briefly touched, no depth
    41-60: mentioned with some detail
    61-80: well covered but could be stronger
    81-100: thoroughly addressed with specifics

  Page-type adjustments (apply BEFORE scoring):
    homepage / landing_page / about / pricing:
      These pages are intent-driven and broad. A brief mention, a link to
      deeper content, or a relevant section heading counts as adequate
      coverage (score 50-70). Do NOT expect in-depth treatment.
    blog_post / case_study / resource:
      These are depth-oriented. Expect specific data, examples, and
      actionable detail. Score strictly against the general scale.
    service / product:
      Expect the trend to be connected to the value proposition or
      differentiators. A clear tie-in is adequate (score 50-70);
      detailed integration with proof points merits 70+.
    documentation:
      Only score trends that are technically relevant. Irrelevant trends
      should get 0 with gap "Not applicable to documentation scope."
    category / faq / other:
      Use reasonable judgment based on the page's stated purpose.

  The trend coverage scores are shown to users as strategic opportunities,
  NOT as quality penalties. Frame gaps as "where you could improve" rather
  than "what is wrong."
"""


# ---------------------------------------------------------------------------
# Core function
# ---------------------------------------------------------------------------

def score_content(
    content_view: str,
    trends_result: Dict[str, Any],
    url: Optional[str] = None,
    prev_scores: Optional[Dict[str, Any]] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Score a page's content against discovered industry trends using the
    configured OpenAI scoring model (default: gpt-5.4-mini).

    Args:
        content_view:  Serialized Markdown from llm_serializer.serialize_for_content_analysis()
        trends_result: Dict from trends_service.discover_trends(); must contain 'trends' list
        url:           The page URL (for logging/context)
        prev_scores:   Optional previous run's scores dict for sequential context.
                       When provided, a summary is injected into the prompt so
                       the model can reference the trajectory in its reasoning.
        language:      ISO 639-1 code for output language (e.g., "nl", "de").
                       All text fields will be returned in this language.

    Returns:
        Dict with keys: scope, sufficiency, freshness, trend_scores,
        overall_score, top_recommendations, model, tokens_used, error
    """
    api_key = os.getenv(OPENAI_API_KEY_ENV, "").strip()
    if not api_key:
        return _error_result(f"Missing {OPENAI_API_KEY_ENV} environment variable")

    if not content_view or len(content_view.strip()) < 20:
        return _error_result("Content view is empty or too short for scoring")
    content_view = limit_content_view(content_view)

    trends = known_trends(trends_result.get("trends"))

    try:
        client = openai_client(api_key, _get_scoring_timeout())
    except ImportError:
        return _error_result("openai package not installed")

    model = _get_scoring_model()

    # Build the user message with both content and trends
    trends_block = json.dumps(trends, indent=2, ensure_ascii=False)
    industry = clip(str(trends_result.get("industry") or "unknown"), MAX_INDUSTRY_CHARS)

    # Build optional previous-run context block
    prev_context = ""
    if prev_scores:
        # Runs of older versions were stored as the model wrote them.
        prev_sufficiency = _pick(prev_scores.get("sufficiency"), _SUFFICIENCY_FIELDS)
        prev_freshness = _pick(prev_scores.get("freshness"), _FRESHNESS_FIELDS)
        prev_overall = _band_for_optional_score(prev_scores.get("overall_score"))
        prev_suff = _band_for_optional_score(prev_sufficiency.get("score"))
        prev_fresh = _band_for_optional_score(prev_freshness.get("score"))
        prev_band = prev_scores.get("overall_band", "")
        prev_context = (
            f"\n\n## Previous Run Context\n"
            f"The last analysis of this page was rated: overall {prev_band or prev_overall}, "
            f"content depth {prev_suff}, freshness {prev_fresh}.\n"
            f"Reference the trajectory in qualitative terms where relevant: explain what "
            f"changed without mentioning raw score values or numeric thresholds.\n"
        )

        # Pass previous canonical IDs so the model can reuse them
        prev_ids = [
            ts["canonical_id"]
            for ts in _known_trend_scores(prev_scores.get("trend_scores"))
            if ts.get("canonical_id")
        ]
        if prev_ids:
            prev_context += (
                f"\n## Previously assigned canonical IDs\n"
                f"{json.dumps(prev_ids)}\n"
                f"Reuse these IDs if the current trends describe the same concepts.\n"
            )

    user_message = (
        f"## Page Content\n\n{content_view}\n\n"
        f"## Industry: {industry}\n\n"
        f"## Discovered Trends\n\n{trends_block}"
        f"{prev_context}"
    )

    # Build system prompt with optional language steering
    i18n_prefix = build_i18n_language_only_prompt(language)
    system_prompt = f"{i18n_prefix}\n\n{_SYSTEM_PROMPT}" if i18n_prefix else _SYSTEM_PROMPT

    logger.info("Scoring content against %d trends (url=%s, model=%s, lang=%s)",
                len(trends), url, model, language)
    t0 = time.monotonic()

    try:
        response = call_llm_with_retry(
            lambda: client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.1,
                max_completion_tokens=SCORING_MAX_TOKENS,
            ),
            label="OpenAI CI scoring",
        )
    except Exception as exc:
        error = provider_error_text(exc)
        logger.error("OpenAI scoring call failed: %s", error)
        return _error_result(f"OpenAI API error: {error}")

    elapsed = round(time.monotonic() - t0, 2)
    logger.info("Scoring completed in %.2fs", elapsed)

    # --- Parse response ---
    raw_content = response.choices[0].message.content or ""

    usage = response.usage
    tokens_used = usage.total_tokens if usage else 0

    parsed = parse_json_response(raw_content)
    if parsed is None:
        return _error_result(
            "Failed to parse JSON from scoring response",
            raw_response=raw_content,
        )

    parsed = _known_fields(parsed)

    # --- Validate component scores independently ---
    extracted = _validate_and_extract_scores(parsed)
    for w in extracted["warnings"]:
        logger.warning("Scoring validation: %s (url=%s)", w, url)

    if not extracted["usable"]:
        return _error_result(
            "LLM response contained no usable scores (sufficiency and freshness both missing/invalid)",
            raw_response=raw_content,
        )

    # --- Compute overall score deterministically ---
    overall = _compute_overall_score(
        extracted["sufficiency_score"],
        extracted["freshness_score"],
        extracted["trend_coverages"],
    )

    parsed = _sanitize_user_facing_score_text(parsed)
    parsed = _sanitize_short_label_fields(parsed)

    return {
        "page_type": extracted["page_type"],
        "scope": parsed["scope"],
        "sufficiency": parsed["sufficiency"],
        "freshness": parsed["freshness"],
        "trend_scores": parsed["trend_scores"],
        "overall_score": overall["overall_score"],
        "overall_band": overall["overall_band"],
        "overall_score_note": overall["overall_score_note"],
        "top_recommendations": parsed["top_recommendations"],
        "top_recommendation_labels": parsed["top_recommendation_labels"],
        "model": model,
        "tokens_used": tokens_used,
        "elapsed_seconds": elapsed,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "url": url,
        "error": None,
    }


# ---------------------------------------------------------------------------
# Helpers (same pattern as trends_service.py)
# ---------------------------------------------------------------------------

def _known_fields(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """The parts of an answer that the prompt asks for, in the expected types.

    Whatever else the model adds is dropped. A page can talk the model into
    writing anything, and the result goes to users and to their agents.
    """
    recommendations = parsed.get("top_recommendations")
    return {
        "page_type": "other",
        "scope": "",
        **_pick(parsed, {"page_type": 40, "scope": _MAX_PROSE_CHARS}),
        "sufficiency": _pick(parsed.get("sufficiency"), _SUFFICIENCY_FIELDS),
        "freshness": _pick(parsed.get("freshness"), _FRESHNESS_FIELDS),
        "trend_scores": _known_trend_scores(parsed.get("trend_scores")),
        "top_recommendations": [
            item
            for item in (recommendations if isinstance(recommendations, list) else [])
            if isinstance(item, str)
        ][:MAX_RECOMMENDATIONS],
        "top_recommendation_labels": parsed.get("top_recommendation_labels"),
    }


def _known_trend_scores(value: Any) -> List[Dict[str, Any]]:
    return [
        _pick(item, _TREND_SCORE_FIELDS)
        for item in (value if isinstance(value, list) else [])[:MAX_TRENDS]
        if isinstance(item, dict)
    ]


def _pick(value: Any, fields: Mapping[str, Optional[int]]) -> Dict[str, Any]:
    """The listed fields that value has: texts cut to size, scores from 0 to 100."""
    picked: Dict[str, Any] = {}
    if not isinstance(value, dict):
        return picked
    for field, max_chars in fields.items():
        if max_chars is None:
            score = _clamp(value.get(field))
            if score is not None:
                picked[field] = score
        elif isinstance(value.get(field), str):
            picked[field] = clip(value[field], max_chars)
    return picked


def _clamp(value: Any, lo: int = 0, hi: int = 100) -> Optional[int]:
    """Coerce *value* to an int in [lo, hi].  Return None if not numeric."""
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(lo, min(hi, n))


def _classify_band(score: int) -> str:
    """Map a 0-100 score to a human-readable band."""
    if score >= 85:
        return "Strong"
    if score >= 70:
        return "Good"
    if score >= 55:
        return "Average"
    if score >= 40:
        return "Weak"
    return "Critical"


def _band_for_optional_score(value: Any) -> str:
    """Return a qualitative band label for a stored internal score."""
    score = _clamp(value)
    return _classify_band(score) if score is not None else "Unknown"


_USER_FACING_SCORE_LEAK_PATTERNS = [
    # "would justify an 85+ score", "merits 90", "warrant a 70/100 rating"
    (
        re.compile(
            r"\b(?:would\s+)?(?:justify|justifies|merit|merits|warrant|warrants)\s+"
            r"(?:an?\s+)?\d{1,3}(?:\+|/100)?\s*(?:score|rating)?\b",
            re.IGNORECASE,
        ),
        "would justify a stronger rating",
    ),
    # "push it into the 90s", "move the page toward the 80s"
    (
        re.compile(
            r"\b(?:push|move|place|get)\s+(?:it|this\s+page|the\s+page)?\s*"
            r"(?:into|toward|towards)\s+(?:the\s+)?(?:high\s+)?(?:80s|90s)\b",
            re.IGNORECASE,
        ),
        "move it into a stronger band",
    ),
    # "in the 90s", "into the high 80s" when discussing rating quality.
    (
        re.compile(r"\b(?:into|within|in|toward|towards)\s+(?:the\s+)?(?:high\s+)?(?:80s|90s)\b", re.IGNORECASE),
        "into a stronger band",
    ),
    # "85+ score", "70/100 score", "90 rating"
    (
        re.compile(r"\b\d{1,3}(?:\+|/100)?\s*(?:score|rating)\b", re.IGNORECASE),
        "stronger rating",
    ),
    # "score of 85", "score around 70", "scoring above 80"
    (
        re.compile(
            r"\b(?:score|scores|scoring|rating)\s+"
            r"(?:of|around|near|above|below|under|over|at|in)\s+\d{1,3}(?:\+|/100)?\b",
            re.IGNORECASE,
        ),
        "rating in that band",
    ),
    # "caps at 60", "capped at 60" in freshness explanations.
    (
        re.compile(r"\b(?:caps|capped|cap)\s+(?:at|around|near)\s+\d{1,3}\b", re.IGNORECASE),
        "limits how high it can be rated",
    ),
]


def _sanitize_score_leaks_in_text(value: str) -> str:
    """Remove leaked internal score thresholds from user-facing prose, cut to size."""
    cleaned = value
    for pattern, replacement in _USER_FACING_SCORE_LEAK_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    # Tidy duplicate spaces introduced by replacements.
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return clip(cleaned.strip(), _MAX_PROSE_CHARS)


def _sanitize_user_facing_score_text(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Sanitize LLM prose fields while preserving numeric fields for the app.

    Numeric score fields remain intact for deterministic banding and alert
    thresholds. Only prose shown to users is sanitized.
    """
    for block_name in ("sufficiency", "freshness"):
        block = parsed.get(block_name)
        if isinstance(block, dict) and isinstance(block.get("reasoning"), str):
            block["reasoning"] = _sanitize_score_leaks_in_text(block["reasoning"])

    for trend in parsed.get("trend_scores") or []:
        if not isinstance(trend, dict):
            continue
        for key in ("gap", "recommendation"):
            if isinstance(trend.get(key), str):
                trend[key] = _sanitize_score_leaks_in_text(trend[key])

    recommendations = parsed.get("top_recommendations")
    if isinstance(recommendations, list):
        parsed["top_recommendations"] = [
            _sanitize_score_leaks_in_text(item) if isinstance(item, str) else item
            for item in recommendations
        ]

    return parsed


def _sanitize_short_label_fields(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize AI-provided short labels without inventing replacements."""
    for trend in parsed.get("trend_scores") or []:
        if not isinstance(trend, dict):
            continue
        topic_label = sanitize_short_label(trend.get("topic_label"))
        if topic_label:
            trend["topic_label"] = topic_label
        else:
            trend.pop("topic_label", None)

        recommendation_label = sanitize_short_label(trend.get("recommendation_label"))
        if not recommendation_label and topic_label:
            recommendation_label = sanitize_short_label(f"Address {topic_label}")
        if recommendation_label:
            trend["recommendation_label"] = recommendation_label
        else:
            trend.pop("recommendation_label", None)

    parsed["top_recommendation_labels"] = sanitize_label_list(
        parsed.get("top_recommendation_labels"),
        limit=3,
    )
    return parsed


def _validate_and_extract_scores(
    parsed: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate and extract component scores from the parsed LLM response.

    Returns a dict with:
        page_type:         str (validated against taxonomy, falls back to "other")
        sufficiency_score: int | None
        freshness_score:   int | None
        trend_coverages:   list[int]  (only valid entries)
        warnings:          list[str]
        usable:            bool (True if at least sufficiency or freshness is present)
    """
    warnings: list[str] = []

    # --- page_type ---
    _VALID_PAGE_TYPES = frozenset([
        "homepage", "service", "product", "category", "blog_post",
        "landing_page", "about", "documentation", "pricing", "faq",
        "case_study", "resource", "other",
    ])
    raw_page_type = parsed.get("page_type", "other")
    if not isinstance(raw_page_type, str) or raw_page_type.strip().lower() not in _VALID_PAGE_TYPES:
        warnings.append(f"page_type '{raw_page_type}' not in taxonomy, defaulting to 'other'")
        page_type = "other"
    else:
        page_type = raw_page_type.strip().lower()

    # --- sufficiency ---
    suff_raw = parsed.get("sufficiency", {})
    sufficiency_score = _clamp(suff_raw.get("score")) if isinstance(suff_raw, dict) else None
    if sufficiency_score is None:
        warnings.append("sufficiency.score missing or invalid")

    # --- freshness ---
    fresh_raw = parsed.get("freshness", {})
    freshness_score = _clamp(fresh_raw.get("score")) if isinstance(fresh_raw, dict) else None
    if freshness_score is None:
        warnings.append("freshness.score missing or invalid")

    # --- trend coverages ---
    trend_coverages: list[int] = []
    for idx, ts in enumerate(parsed.get("trend_scores", [])):
        if not isinstance(ts, dict):
            warnings.append(f"trend_scores[{idx}]: not a dict, skipped")
            continue
        cov = _clamp(ts.get("coverage"))
        if cov is None:
            warnings.append(f"trend_scores[{idx}]: coverage missing or invalid, skipped")
            continue
        trend_coverages.append(cov)

    usable = sufficiency_score is not None or freshness_score is not None

    return {
        "page_type": page_type,
        "sufficiency_score": sufficiency_score,
        "freshness_score": freshness_score,
        "trend_coverages": trend_coverages,
        "warnings": warnings,
        "usable": usable,
    }


def _compute_overall_score(
    sufficiency_score: Optional[int],
    freshness_score: Optional[int],
    _trend_coverages: list[int],  # kept for interface stability; not used in score
) -> Dict[str, Any]:
    """Deterministically compute overall_score and band.

    Formula: 0.7 × sufficiency + 0.3 × freshness
    Trend coverage is intentionally excluded: it represents strategic
    opportunities, not content quality deficits.

    Returns dict with overall_score (int | None), overall_band (str | None),
    and overall_score_note (str | None).
    """
    if sufficiency_score is None and freshness_score is None:
        return {
            "overall_score": None,
            "overall_band": None,
            "overall_score_note": "Both sufficiency and freshness scores missing; cannot compute overall score.",
        }

    # Use 0 as fallback for a missing component (penalise rather than inflate)
    suff = sufficiency_score if sufficiency_score is not None else 0
    fresh = freshness_score if freshness_score is not None else 0

    score = round(0.7 * suff + 0.3 * fresh)
    return {
        "overall_score": score,
        "overall_band": _classify_band(score),
        "overall_score_note": None,
    }



def _error_result(
    message: str,
    raw_response: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a standardised error dict."""
    logger.warning("Content scoring error: %s", message)
    result: Dict[str, Any] = {
        "page_type": None,
        "scope": None,
        "sufficiency": {},
        "freshness": {},
        "trend_scores": [],
        "overall_score": None,
        "overall_band": None,
        "overall_score_note": message,
        "top_recommendations": [],
        "top_recommendation_labels": [],
        "model": _get_scoring_model(),
        "tokens_used": 0,
        "elapsed_seconds": 0,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "url": None,
        "error": message,
    }
    if raw_response is not None:
        result["raw_response"] = clip(raw_response, MAX_RAW_RESPONSE_CHARS)
    return result

