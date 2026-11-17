"""
Content Analysis · Trend Discovery  (ca_trends.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Takes a serialized "Content View" (from ca_serializer.py) and queries
Perplexity Sonar to discover current real-world industry trends relevant
to the page's content.

Calls Perplexity's Agent API through the OpenAI SDK (see perplexity_agent.py);
no extra dependency required.

Pipeline position:  Extract → Serialize → **Discover Trends** → Score
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sleepwalker import perplexity_agent
from sleepwalker.ca_utils import call_llm_with_retry, parse_json_response, build_i18n_system_prompt_ci

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PERPLEXITY_API_KEY_ENV = "PERPLEXITY_API_KEY"
PERPLEXITY_BASE_URL = perplexity_agent.PERPLEXITY_AGENT_BASE_URL
PERPLEXITY_MAX_TOKENS = 1500          # cap output to prevent truncation
MAX_TRENDS = 5                        # hard limit on trend count


def _get_model() -> str:
    return os.getenv("PERPLEXITY_MODEL", "sonar")


def _get_timeout() -> int:
    return int(os.getenv("PERPLEXITY_TIMEOUT_SECONDS", "30"))


_CITATION_RE = re.compile(r"\[(?:web:)?\d+\]")


def _strip_citations(text: str) -> str:
    """Remove citation markers like [1], [2][3], [web:4] and normalise whitespace."""
    text = _CITATION_RE.sub("", text)
    # Collapse multiple spaces, trim space before punctuation
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()


def _clean_citation_text(trend: Dict[str, Any]) -> Dict[str, Any]:
    """Strip citation markers from all string fields in a trend dict."""
    cleaned = {}
    for k, v in trend.items():
        cleaned[k] = _strip_citations(v) if isinstance(v, str) else v
    return cleaned

# ---------------------------------------------------------------------------
# System prompt: instructs Sonar on what to return
# ---------------------------------------------------------------------------

def _build_system_prompt() -> str:
    """Build the system prompt with the current date computed dynamically."""
    now = datetime.now(timezone.utc)
    current_date = now.strftime("%B %Y")  # e.g. "March 2026"
    return f"""\
You are a content trends analyst. Your task has three steps:

STEP 1: IDENTIFY THE INDUSTRY
First, determine what industry or business category this page belongs to.
Examples: "digital marketing agency", "healthcare software", "e-commerce fashion",
"B2B SaaS", "legal services". Be specific, not just "technology" or "services".

STEP 2: SEARCH FOR INDUSTRY TRENDS
Search for exactly {MAX_TRENDS} current trends in THAT industry. Use the industry
name as your search context, NOT the brand or company name from the page.
For example, if the industry is "digital marketing agency", search for
"digital marketing agency trends {current_date}", NOT the company's name.

STEP 3: CITE AUTHORITATIVE SOURCES
Cite authoritative sources relevant to the identified industry:
- Industry publications and trade journals
- Research firms and analysts
- News outlets covering the industry
- Trade associations and official reports

Do NOT cite the page's own domain or competitor company websites.

Rules:
- Return exactly {MAX_TRENDS} trends: no more, no fewer.
- Each trend must be something actively happening NOW (as of {current_date}),
  not general advice or evergreen best practices.
- Focus on industry/market/content trends, NOT technical SEO or web performance.
- Be specific: "AI-powered clinical decision support adoption" is good;
  "AI is growing" is too vague.
- Keep descriptions concise (2-3 sentences max).
- Keep opportunity suggestions actionable and specific to the page.

Return ONLY a valid JSON object (no markdown fences, no commentary) with this
exact structure:
{{
  "industry": "<detected industry, e.g. digital marketing agency>",
  "trends": [
    {{
      "topic": "<concise trend title>",
      "description": "<2-3 sentence description with specific details>",
      "relevance": "high|medium|low",
      "opportunity": "<1 sentence: how the page could leverage this trend>"
    }}
  ]
}}
"""


# ---------------------------------------------------------------------------
# Core function
# ---------------------------------------------------------------------------

def discover_trends(
    content_view: str,
    url: Optional[str] = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Query Perplexity Sonar to discover current industry trends for a page.

    Args:
        content_view: Serialized Markdown from llm_serializer.serialize_for_content_analysis()
        url:          The page URL (for logging/context)
        language:     ISO 639-1 language code (e.g., "en", "nl", "de")
        country:      ISO 3166-1 alpha-2 country code (e.g., "US", "NL", "DE")

    Returns:
        Dict with keys: industry, trends (list), citations (list of URLs),
        model, tokens_used, analysis_date, error (if any)
    """
    api_key = os.getenv(PERPLEXITY_API_KEY_ENV, "").strip()
    if not api_key:
        return _error_result(f"Missing {PERPLEXITY_API_KEY_ENV} environment variable")

    if not content_view or len(content_view.strip()) < 20:
        return _error_result("Content view is empty or too short for meaningful analysis")

    # Lazy-import to avoid hard dependency at module level
    try:
        from openai import OpenAI
    except ImportError:
        return _error_result("openai package not installed (required for Perplexity API)")

    model = _get_model()

    client = OpenAI(
        api_key=api_key,
        base_url=PERPLEXITY_BASE_URL,
        timeout=_get_timeout(),
    )

    user_message = (
        f"Analyse the following page content and identify current industry trends:\n\n"
        f"{content_view}"
    )

    # System prompt + optional i18n context (CI-specific)
    i18n_prompt = build_i18n_system_prompt_ci(language, country)
    base_system_prompt = _build_system_prompt()
    logger.info("discover_trends i18n: language=%s, country=%s, i18n_prompt=%s",
                language, country, i18n_prompt[:80] if i18n_prompt else None)
    system_prompt = f"{i18n_prompt}\n\n{base_system_prompt}" if i18n_prompt else base_system_prompt

    logger.info("Querying Perplexity Sonar for trends (url=%s, model=%s)", url, model)
    t0 = time.monotonic()

    try:
        response = call_llm_with_retry(
            lambda: perplexity_agent.create_response(
                client,
                model=model,
                prompt=user_message,
                instructions=system_prompt,
                max_output_tokens=PERPLEXITY_MAX_TOKENS,
                temperature=0.1,
            ),
            label="Perplexity",
        )
    except Exception as exc:
        logger.exception("Perplexity API call failed")
        return _error_result(f"Perplexity API error: {exc}")

    elapsed = round(time.monotonic() - t0, 2)
    logger.info("Perplexity responded in %.2fs", elapsed)

    # --- Parse response ---
    raw_content = perplexity_agent.response_text(response)
    citations = perplexity_agent.search_result_urls(response)
    tokens_used = perplexity_agent.total_tokens(response)

    # Parse the JSON from the response
    parsed = parse_json_response(raw_content)
    if parsed is None:
        return _error_result(
            "Failed to parse JSON from Perplexity response",
            raw_response=raw_content,
            citations=citations,
        )

    # Enforce hard limit on trend count (LLM may ignore the instruction)
    trends = parsed.get("trends", [])
    if len(trends) > MAX_TRENDS:
        logger.info("Truncating %d trends to %d", len(trends), MAX_TRENDS)
        trends = trends[:MAX_TRENDS]

    # Strip citation markers ([1], [2][3], etc.) and normalise whitespace
    trends = [_clean_citation_text(t) for t in trends]

    # Filter out citations from the page's own domain
    filtered_citations = _filter_own_domain(citations, url)

    return {
        "industry": parsed.get("industry", "unknown"),
        "trends": trends,
        "citations": filtered_citations,
        "model": model,
        "tokens_used": tokens_used,
        "elapsed_seconds": elapsed,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "url": url,
        "error": None,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _filter_own_domain(citations: List[str], url: Optional[str]) -> List[str]:
    """Filter out citations that match the page's own domain.

    We don't want to cite the page being analyzed as a source for trends.
    """
    if not citations or not url:
        return citations

    # Extract domain from the URL being analyzed
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        own_domain = parsed.netloc.lower().replace("www.", "")
    except Exception:
        return citations

    if not own_domain:
        return citations

    filtered = [c for c in citations if own_domain not in c.lower()]

    if len(filtered) < len(citations):
        logger.info("Filtered %d citation(s) matching own domain: %s",
                    len(citations) - len(filtered), own_domain)

    return filtered


def _error_result(
    message: str,
    raw_response: Optional[str] = None,
    citations: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Return a standardised error dict."""
    logger.warning("Trends discovery error: %s", message)
    result: Dict[str, Any] = {
        "industry": None,
        "trends": [],
        "citations": citations or [],
        "model": _get_model(),
        "tokens_used": 0,
        "elapsed_seconds": 0,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "url": None,
        "error": message,
    }
    if raw_response is not None:
        result["raw_response"] = raw_response
    return result

