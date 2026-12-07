"""
AI Citations · Multi-Platform Query & Analysis  (ac_query.py)

Part of the AI Citations pipeline (ac_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Queries AI platforms (Perplexity, OpenAI) with user prompts, then analyses
each response for brand name, exact URL, and domain mentions, in both body
text and citations.

Pipeline position:  Extract → Serialize → Generate Prompts → **Query & Analyse**
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urljoin, urlparse

from sleepwalker import perplexity_agent
from sleepwalker.ac_models import (
    VISIBILITY_MODEL_CATALOG,
    default_model_for_platform,
    timeout_seconds_for_model,
)
from sleepwalker.ca_utils import call_llm_with_retry, build_i18n_system_prompt
from sleepwalker.storable import storable_text
from sleepwalker.search_trace import (
    capture_off_trace,
    gemini_search_trace_enabled,
    gemini_trace,
    perplexity_agent_trace,
    responses_api_trace,
    strip_provider_tracking,
    without_search_trace,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Type definitions
# ---------------------------------------------------------------------------

# Single-platform identifiers. The wire format ("platform" arg of
# query_citations) accepts a single id, a CSV like "perplexity,grok", or the
# legacy "all" keyword (kept as Perplexity+OpenAI so saved tests that use it
# keep the same platforms).
AIPlatform = Literal["perplexity", "openai", "grok", "gemini"]
_VALID_PLATFORMS = frozenset(VISIBILITY_MODEL_CATALOG)
_LEGACY_ALL_PLATFORMS = ["perplexity", "openai"]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Perplexity: default model comes from the visibility model catalog. Calls go
# to the Agent API (see perplexity_agent.py); catalog ids keep the legacy
# Sonar names and are translated per call.
PERPLEXITY_API_KEY_ENV = "PERPLEXITY_API_KEY"
PERPLEXITY_BASE_URL = perplexity_agent.PERPLEXITY_AGENT_BASE_URL
PERPLEXITY_MAX_TOKENS = 1500
PERPLEXITY_MODEL_DEFAULT = default_model_for_platform("perplexity")

# OpenAI: default model comes from the visibility model catalog; must
# support the Responses API + forced web_search tool.
OPENAI_API_KEY_ENV = "OPENAI_API_KEY"
OPENAI_WEB_SEARCH_MODEL = default_model_for_platform("openai")

# xAI Grok: OpenAI-SDK compatible; uses Responses API + web_search tool.
XAI_API_KEY_ENV = "XAI_API_KEY"
XAI_BASE_URL = "https://api.x.ai/v1"
XAI_GROK_MODEL_DEFAULT = default_model_for_platform("grok")

# Google Gemini: uses the native google-genai SDK (not OpenAI-compatible for
# our use case: the OpenAI-shim endpoint at v1beta/openai/ does not expose
# Google Search grounding, which is the source of citations we need).
# Citations come back as vertexaisearch.cloud.google.com redirect URLs that
# we resolve to canonical publisher URLs in _resolve_gemini_redirect.
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
GEMINI_MODEL_DEFAULT = default_model_for_platform("gemini")
GEMINI_TIMEOUT_MS_DEFAULT = 45_000
GEMINI_MAX_WORKERS_DEFAULT = 2
GEMINI_REDIRECT_HOST = "vertexaisearch.cloud.google.com"
GEMINI_REDIRECT_TIMEOUT_SECONDS = 3.0
# Location-header hops to follow on the Google side before giving up.
# A single hop normally resolves; the cap only guards against loops.
GEMINI_REDIRECT_MAX_HOPS = 3


def _get_perplexity_model() -> str:
    return os.getenv("PERPLEXITY_MODEL", PERPLEXITY_MODEL_DEFAULT)


def _get_openai_model() -> str:
    return os.getenv("OPENAI_WEB_SEARCH_MODEL", OPENAI_WEB_SEARCH_MODEL)


def _get_grok_model() -> str:
    return os.getenv("XAI_GROK_MODEL", XAI_GROK_MODEL_DEFAULT)


def _get_gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", GEMINI_MODEL_DEFAULT)


def _get_gemini_timeout_ms() -> int:
    raw = os.getenv("GEMINI_TIMEOUT_MS", "").strip()
    if not raw:
        return GEMINI_TIMEOUT_MS_DEFAULT
    try:
        return max(5_000, min(int(raw), 120_000))
    except ValueError:
        logger.warning("Invalid GEMINI_TIMEOUT_MS=%r; using default", raw)
        return GEMINI_TIMEOUT_MS_DEFAULT


def _get_gemini_max_workers() -> int:
    raw = os.getenv("GEMINI_MAX_WORKERS", "").strip()
    if not raw:
        return GEMINI_MAX_WORKERS_DEFAULT
    try:
        return max(1, min(int(raw), 5))
    except ValueError:
        logger.warning("Invalid GEMINI_MAX_WORKERS=%r; using default", raw)
        return GEMINI_MAX_WORKERS_DEFAULT


def _get_timeout() -> int:
    return int(os.getenv("AC_TIMEOUT_SECONDS", "30"))


def _parse_platforms(spec: str) -> List[str]:
    """Parse the wire-format platform spec into an ordered list of platform ids.

    Accepts:
      - single id: 'perplexity', 'openai', 'grok', 'gemini'
      - CSV: 'perplexity,openai,grok,gemini' (any order, dedup'd, order preserved)
      - legacy 'all': maps to ['perplexity','openai'] (not including grok or
        gemini) so saved tests that use it keep their cost and behavior
    Returns [] if no valid ids present.
    """
    if not spec:
        return []
    if spec.strip().lower() == "all":
        return list(_LEGACY_ALL_PLATFORMS)
    seen: set = set()
    out: List[str] = []
    for raw in spec.split(","):
        p = raw.strip().lower()
        if p in _VALID_PLATFORMS and p not in seen:
            seen.add(p)
            out.append(p)
    return out


# ---------------------------------------------------------------------------
# Mention detection helpers
# ---------------------------------------------------------------------------

# Patterns for inline citation-style references found in AI response bodies.
# These are source attributions, not organic prose mentions, and should be
# stripped before body mention analysis to avoid inflating body_mentions flags
# with brand/domain substrings that appear only inside citations.
_INLINE_CITATION_PATTERNS = (
    # Markdown inline links: [display](url), removed entirely (both display
    # text and href). Display text in AI responses is almost always a source
    # title/domain, not prose.
    re.compile(r"\[[^\]]*\]\([^)]+\)"),
    # Parenthetical URLs with scheme: (https://example.com/path)
    re.compile(r"\(https?://[^)\s]+\)", re.IGNORECASE),
    # Parenthetical bare domains: (example.com), (example.co.uk).
    # TLD requires 2+ letters to avoid false positives on prose like
    # "(e.g.)", "(i.e.)", "(U.S.)".
    re.compile(r"\([\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\)", re.IGNORECASE),
)


def _strip_inline_citations(text: str) -> str:
    """Remove inline citation patterns from body text before mention analysis.

    AI responses cite sources inline with patterns like `(example.com)` or
    `[display](url)`. These are attributions, not organic brand/URL mentions,
    and double-count with the separate `citations` array. Returns a cleaned
    copy of `text`; the original raw_text is preserved elsewhere for display.

    Patterns replaced with a single space to preserve word boundaries.
    """
    if not text:
        return ""
    cleaned = text
    for pat in _INLINE_CITATION_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    return cleaned


def _tokenize_mention_text(text: str) -> List[str]:
    """Return case-insensitive alphanumeric tokens for brand matching.

    Matching complete tokens keeps short brands such as "ERK" from matching
    inside ordinary words like "werkgever" or "netwerk", while still allowing
    casing variants such as "Acme"/"ACME".
    """
    return re.findall(r"[a-z0-9]+", text.casefold())


def _contains_token_sequence(text: str, phrase: str) -> bool:
    """Return True when phrase appears as adjacent complete tokens in text."""
    phrase_tokens = _tokenize_mention_text(phrase)
    if not phrase_tokens:
        return False

    text_tokens = _tokenize_mention_text(text)
    token_count = len(phrase_tokens)
    if len(text_tokens) < token_count:
        return False

    for idx in range(0, len(text_tokens) - token_count + 1):
        if text_tokens[idx : idx + token_count] == phrase_tokens:
            return True
    return False


def _detect_mentions(
    text: str,
    brand_name: str,
    url: str,
    domain: str,
) -> Dict[str, Any]:
    """Check a text block (body) for brand, URL, and domain mentions.

    Used for free-text body analysis only. For citation URL classification,
    use _classify_citation_urls().

    - brand_mentioned: brand name appears in text
    - url_mentioned: exact URL appears in text
    - domain_mentioned: apex domain (or www. variant) appears, excluding other subdomains
    """
    text_lower = text.lower()

    # Brand/name matching is case-insensitive but token-boundary-aware. This
    # catches casing variants like "Acme"/"ACME" without matching short brands
    # inside ordinary words like "ERK" in "werkgever" or "netwerk".
    brand_mentioned = _contains_token_sequence(text, brand_name) if brand_name else False
    url_mentioned = url.lower().rstrip("/") in text_lower.replace(" ", "")

    # Domain matching: match the apex (example.com) or www. variant
    # (www.example.com), but not other subdomains (blog.example.com) or FQDN
    # extensions (example.com.br). A plain substring check (`domain_lower in
    # text_lower`) would count `blog.example.com` as a domain mention because
    # `example.com` appears inside it; this regex enforces host boundaries.
    #
    # Lookbehind:  no preceding alphanumeric, dot, or hyphen, so `xexample.com`
    #              and `blog.example.com` both fail (the apex is part of a
    #              longer hostname).
    # Lookaheads: (1) no following alphanumeric/hyphen, so `example.com1` fails;
    #             (2) no `.` followed by alphanumeric, so `example.com.br` and
    #             `example.com.evil` both fail. A bare trailing `.` (sentence
    #             terminator) still passes because the dot has no alphanumeric
    #             after it.
    #
    # Mirrors the frontend host-boundary regex in `aiMarkdown.ts` /
    # `App.vue::highlightMentions` and the apex-only semantics of
    # `_classify_citation_urls`.
    domain_lower = domain.lower()
    domain_mentioned = False
    if domain_lower:
        pattern = (
            r"(?<![a-z0-9.\-])"
            r"(?:www\.)?"
            + re.escape(domain_lower) +
            r"(?![a-z0-9\-])"
            r"(?!\.[a-z0-9])"
        )
        if re.search(pattern, text_lower):
            domain_mentioned = True

    return {
        "brand_mentioned": brand_mentioned,
        "url_mentioned": url_mentioned,
        "domain_mentioned": domain_mentioned,
    }


def _brand_in_citation_urls(citations: List[str], brand_name: str) -> bool:
    """Return True when brand appears as complete URL token(s) in citations.

    Citation URLs are conventionally lowercase, so this match is
    case-insensitive. It is still token-boundary-aware so short brands like
    "ERK" match `/hoe-erk-doet-het/` but not `werkgever.example` or
    `bankperks.example`. Exact URL/domain citation classification is handled
    separately by _classify_citation_urls().
    """
    brand_tokens = _tokenize_mention_text(brand_name)
    if not brand_tokens:
        return False

    token_count = len(brand_tokens)
    for citation in citations:
        citation_tokens = _tokenize_mention_text(citation)
        if len(citation_tokens) < token_count:
            continue
        for idx in range(0, len(citation_tokens) - token_count + 1):
            if citation_tokens[idx:idx + token_count] == brand_tokens:
                return True
    return False


def _extract_domain(url: str) -> str:
    """Extract domain from URL, stripping www. prefix."""
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = parsed.hostname or ""
    return host.removeprefix("www.")


def _parse_url_parts(url: str) -> tuple[str, str]:
    """Parse a URL into (apex_host, normalized_path).

    - Scheme is ignored (http/https/missing all treated the same).
    - `www.` prefix is stripped for apex comparison.
    - Empty path is normalized to '/'.
    - Returns ('', '') if unparseable.
    """
    if not url:
        return ("", "")
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.hostname or "").lower()
    apex = host.removeprefix("www.")
    path = parsed.path or "/"
    return (apex, path)


def _classify_citation_urls(citations: List[str], user_url: str) -> Dict[str, bool]:
    """Classify citation URLs against the user's URL.

    Semantics (per-citation mutually exclusive, aggregated per-prompt inclusive):
    - Same apex host + same path  → counts toward url_mentioned
    - Same apex host + different path → counts toward domain_mentioned
    - Different host (including other subdomains) → neither

    "Same apex host" means citation host is exactly the user's apex or the
    `www.` variant. Other subdomains (e.g., blog.example.com) are excluded,
    matching existing apex-only policy.
    """
    user_apex, user_path = _parse_url_parts(user_url)
    if not user_apex:
        return {"url_mentioned": False, "domain_mentioned": False}

    url_matched = False
    domain_matched = False
    for cit in citations:
        if not cit:
            continue
        parsed = urlparse(cit if "://" in cit else f"https://{cit}")
        cit_host_raw = (parsed.hostname or "").lower()
        if not cit_host_raw:
            continue
        cit_apex = cit_host_raw.removeprefix("www.")
        if cit_apex != user_apex:
            continue
        # Only apex or `www.apex` are considered same host (exclude other subdomains)
        if cit_host_raw != cit_apex and cit_host_raw != f"www.{cit_apex}":
            continue
        cit_path = parsed.path or "/"
        if cit_path == user_path:
            url_matched = True
        else:
            domain_matched = True
    return {"url_mentioned": url_matched, "domain_mentioned": domain_matched}


def _int_or_none(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _model_family(model_id: str) -> str:
    """Drop a provider prefix: "perplexity/sonar" -> "sonar"."""
    return model_id.strip().lower().rsplit("/", 1)[-1]


# A dated or numbered snapshot of the requested id: -2026-03-17, -0309, -001.
_SNAPSHOT_SUFFIX = re.compile(r"-\d[\d-]*")


def _answered_model_metadata(platform: str, requested: str, answered: Any) -> Dict[str, Any]:
    """Record the model the provider says answered and flag substitutions.

    Providers re-route deprecated ids to newer models without returning an
    error (for example, Google answers gemini-3.7-flash with gemini-3.8-flash),
    so the requested id alone can misdescribe a stored result. Dated
    snapshots (gpt-6-luna-2026-09-22) and provider prefixes are not
    substitutions; a different variant (gemini-3.6-flash-lite for
    gemini-3.6-flash) is.
    """
    if not isinstance(answered, str) or not answered.strip():
        return {}
    answered_id = answered.strip()
    expected = perplexity_agent.agent_model_id(requested) if platform == "perplexity" else requested
    expected_family = _model_family(expected or "")
    answered_family = _model_family(answered_id)
    same_model = answered_family == expected_family or (
        answered_family.startswith(expected_family)
        and _SNAPSHOT_SUFFIX.fullmatch(answered_family[len(expected_family):]) is not None
    )
    substituted = bool(expected_family) and not same_model
    if substituted:
        logger.warning("%s answered with %s for requested model %s", platform, answered_id, requested)
    return {"answered_model": answered_id, "model_substituted": substituted}


def _responses_api_metadata(provider: str, platform: str, model: str, response: Any) -> Dict[str, Any]:
    """Token, search-call and answered-model metadata for Responses API calls."""
    usage = getattr(response, "usage", None)
    usage_metadata: Dict[str, int] = {}
    if usage is not None:
        for attr in ("input_tokens", "output_tokens", "total_tokens"):
            value = _int_or_none(getattr(usage, attr, None))
            if value is not None:
                usage_metadata[attr] = value
        reasoning = _int_or_none(
            getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", None)
        )
        if reasoning is not None:
            usage_metadata["reasoning_tokens"] = reasoning
    web_search_calls = sum(
        1
        for item in (getattr(response, "output", None) or [])
        if getattr(item, "type", None) == "web_search_call"
    )
    metadata: Dict[str, Any] = {
        "provider": provider,
        "model": model,
        "usage": usage_metadata,
        "web_search_call_count": web_search_calls,
    }
    metadata.update(_answered_model_metadata(platform, model, getattr(response, "model", None)))
    return metadata


def _analyse_single_prompt_perplexity(
    client,
    model: str,
    prompt: str,
    brand_name: str,
    url: str,
    domain: str,
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """Query Perplexity Sonar through the Agent API and analyse the response."""
    t0 = time.monotonic()

    try:
        response = call_llm_with_retry(
            lambda: perplexity_agent.create_response(
                client,
                model=model,
                prompt=prompt,
                instructions=build_i18n_system_prompt(language, country),
                max_output_tokens=PERPLEXITY_MAX_TOKENS,
                temperature=0.1,
            ),
            label="Perplexity AC",
        )
    except Exception as exc:
        logger.warning("Perplexity query failed for prompt '%s': %s", prompt[:60], exc)
        return _error_prompt_result(prompt, str(exc))

    elapsed = round(time.monotonic() - t0, 2)
    raw_text = perplexity_agent.response_text(response)
    citations = perplexity_agent.search_result_urls(response)
    tokens_used = perplexity_agent.total_tokens(response)
    provider_metadata: Dict[str, Any] = {
        "provider": "perplexity",
        "model": model,
        "usage": perplexity_agent.usage_metadata(response),
        "search_query_count": len(perplexity_agent.search_queries(response)),
        "search_result_count": len(citations),
    }
    provider_metadata.update(_answered_model_metadata("perplexity", model, response.get("model")))

    return _build_prompt_result(
        prompt,
        raw_text,
        citations,
        brand_name,
        url,
        domain,
        tokens_used,
        elapsed,
        provider_metadata=provider_metadata,
        search_trace=perplexity_agent_trace(response),
    )


def _sanitize_citation_url(url: str) -> str:
    """Strip provider tracking params appended by Responses-API web_search.

    OpenAI emits `?utm_source=openai`; xAI Grok may emit `?utm_source=xai`
    (stripped defensively). Both break exact-match comparison in
    `_detect_mentions` / `_classify_citation_urls` if left in place.
    """
    return strip_provider_tracking(url).rstrip("?&")


def _citation_dedup_key(url: str) -> str:
    """Normalization key for citation deduplication. Display value is preserved.

    Rules (product-confirmed):
      - trailing slash on path → same (stripped from key)
      - http vs https          → same (scheme dropped from key)
      - case differences       → same (key lowercased)
      - query string           → different (preserved in key)
    """
    if not url:
        return ""
    s = url.strip()
    # Drop scheme so http:// and https:// hash to the same key
    for prefix in ("https://", "http://"):
        if s.lower().startswith(prefix):
            s = s[len(prefix):]
            break
    # Split path from query so trailing-slash collapse only touches the path
    if "?" in s:
        path_part, query_suffix = s.split("?", 1)
        query_suffix = "?" + query_suffix
    else:
        path_part, query_suffix = s, ""
    if path_part.endswith("/"):
        path_part = path_part[:-1]
    return (path_part + query_suffix).lower()


def _dedupe_citations(citations: List[str]) -> List[str]:
    """Deduplicate citations preserving first-seen order and display form.

    Some providers (notably OpenAI Responses API annotations) emit the same
    URL multiple times when the model footnotes one source repeatedly. We
    collapse those into a single entry, keeping the URL exactly as the
    model first emitted it.
    """
    if not citations:
        return []
    seen: set = set()
    out: List[str] = []
    for c in citations:
        if not c:
            continue
        key = _citation_dedup_key(c)
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def _analyse_single_prompt_openai(
    client,
    model: str,
    prompt: str,
    brand_name: str,
    url: str,
    domain: str,
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """Query OpenAI with web search and analyse the response."""
    t0 = time.monotonic()

    # Build messages with optional i18n system prompt
    messages: List[Dict[str, str]] = []
    i18n_prompt = build_i18n_system_prompt(language, country)
    if i18n_prompt:
        messages.append({"role": "system", "content": i18n_prompt})
    messages.append({"role": "user", "content": prompt})

    try:
        # Responses API with forced web_search. The include adds each search's
        # pages to the search calls in the response; it does not change the
        # search or the answer.
        response = call_llm_with_retry(
            lambda: client.responses.create(
                model=model,
                tools=[{"type": "web_search"}],
                tool_choice={"type": "web_search"},
                include=["web_search_call.action.sources"],
                input=messages,
            ),
            label="OpenAI Web Search AC",
        )
    except Exception as exc:
        logger.warning("OpenAI web search failed for prompt '%s': %s", prompt[:60], exc)
        return _error_prompt_result(prompt, str(exc))

    elapsed = round(time.monotonic() - t0, 2)

    # Extract text and citations from Responses API output
    raw_text = getattr(response, "output_text", "") or ""

    citations: List[str] = []
    for item in (getattr(response, "output", None) or []):
        if getattr(item, "type", None) != "message":
            continue
        for content in (getattr(item, "content", None) or []):
            for ann in (getattr(content, "annotations", None) or []):
                if getattr(ann, "type", None) == "url_citation":
                    url_val = getattr(ann, "url", None)
                    if url_val:
                        citations.append(_sanitize_citation_url(url_val))

    usage = getattr(response, "usage", None)
    tokens_used = getattr(usage, "total_tokens", 0) if usage else 0

    return _build_prompt_result(
        prompt,
        raw_text,
        citations,
        brand_name,
        url,
        domain,
        tokens_used,
        elapsed,
        provider_metadata=_responses_api_metadata("openai", "openai", model, response),
        search_trace=responses_api_trace(response),
    )


def _analyse_single_prompt_grok(
    client,
    model: str,
    prompt: str,
    brand_name: str,
    url: str,
    domain: str,
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """Query xAI Grok via the Responses API + web_search and analyse.

    xAI exposes an OpenAI-compatible SDK (override base_url to api.x.ai/v1).
    Live Search on Chat Completions is deprecated; the Responses API returns
    citations as `output[*].content[*].annotations[*].url_citation.url`,
    the same shape as OpenAI's branch, so extraction/sanitisation is identical.
    """
    t0 = time.monotonic()

    messages: List[Dict[str, str]] = []
    i18n_prompt = build_i18n_system_prompt(language, country)
    if i18n_prompt:
        messages.append({"role": "system", "content": i18n_prompt})
    messages.append({"role": "user", "content": prompt})

    try:
        # xAI bills web_search per call (USD 5 per 1k) plus the search content
        # it feeds back as input tokens, which dominate grok probe cost.
        # max_search_results is not in xAI's current tool docs, but capping it
        # at 5 cuts input tokens by about a third while still yielding a full
        # set of citations.
        # Note: xAI's Responses API rejects `tool_choice={"type": "web_search"}`
        # (only function-style tool_choice is supported). With web_search in
        # `tools` and a factual prompt, grok models invoke it on their own.
        response = call_llm_with_retry(
            lambda: client.responses.create(
                model=model,
                tools=[{"type": "web_search", "max_search_results": 5}],
                input=messages,
            ),
            label="Grok Web Search AC",
        )
    except Exception as exc:
        logger.warning("Grok web search failed for prompt '%s': %s", prompt[:60], exc)
        return _error_prompt_result(prompt, str(exc))

    elapsed = round(time.monotonic() - t0, 2)
    raw_text = getattr(response, "output_text", "") or ""

    citations: List[str] = []
    for item in (getattr(response, "output", None) or []):
        if getattr(item, "type", None) != "message":
            continue
        for content in (getattr(item, "content", None) or []):
            for ann in (getattr(content, "annotations", None) or []):
                if getattr(ann, "type", None) == "url_citation":
                    url_val = getattr(ann, "url", None)
                    if url_val:
                        citations.append(_sanitize_citation_url(url_val))

    usage = getattr(response, "usage", None)
    tokens_used = getattr(usage, "total_tokens", 0) if usage else 0

    return _build_prompt_result(
        prompt,
        raw_text,
        citations,
        brand_name,
        url,
        domain,
        tokens_used,
        elapsed,
        provider_metadata=_responses_api_metadata("xai", "grok", model, response),
        search_trace=responses_api_trace(response),
    )


def _resolve_gemini_redirect(url: str) -> str:
    """Resolve a Gemini grounding redirect to the publisher URL it points at.

    Gemini's Google Search grounding returns citation URLs of the form
        https://vertexaisearch.cloud.google.com/grounding-api-redirect/<token>
    which have host=google and would break brand/domain matching in
    `_classify_citation_urls`. We read the redirect's Location header from
    Google's endpoint without following through to the publisher:

    - The publisher never sees us, so bot walls and slow origins cannot fail
      the resolve. Publishers that hang or answer 403 to datacenter clients
      would otherwise leave their citations unresolved.
    - The Location value is what Gemini actually cited. Publisher-side
      redirect chains can drift to another domain entirely (for example
      brand.example -> brand-shop.example), which would corrupt domain
      matching.
    - Google answers HEAD quickly with an absolute Location, tolerates the
      resolver pool's parallelism, and keeps tokens resolvable for at least
      the documented ~30 days.

    Best-effort: on any failure (network errors after one quick retry, a
    non-redirect answer such as an expired or invalid token, a transient
    429/5xx twice, a non-http(s) Location, or any parsing surprise) the input
    is returned unchanged (caller never crashes; brand-match just stays false
    for that one). The blanket except means one malformed Location degrades a
    single citation and never aborts the prompt batch.
    """
    if not url or GEMINI_REDIRECT_HOST not in url:
        return url
    try:
        # Hostname confirmation behind the fast substring pre-filter: a
        # publisher URL that merely mentions the redirect host in its path
        # or query is a citation, not a redirect: it must pass through
        # untouched and the publisher must never be contacted.
        if (urlparse(url).hostname or "").lower() != GEMINI_REDIRECT_HOST:
            return url

        # Deferred import: ac_query must stay importable (and the resolver
        # must degrade, not crash) in environments without requests.
        import requests

        current = url
        for _hop in range(GEMINI_REDIRECT_MAX_HOPS):
            resp = None
            for attempt in range(2):
                try:
                    resp = requests.head(
                        current,
                        allow_redirects=False,
                        timeout=GEMINI_REDIRECT_TIMEOUT_SECONDS,
                    )
                except Exception:
                    if attempt == 1:
                        raise  # contained by the outer blanket except
                    continue
                if attempt == 0 and (
                    resp.status_code == 429 or resp.status_code >= 500
                ):
                    # Transient server answer: one quick retry, like a
                    # network error. Anything else is definitive.
                    continue
                break
            location = (resp.headers.get("Location") or "").strip()
            if resp.status_code not in (301, 302, 303, 307, 308) or not location:
                # A definitive non-redirect answer (e.g. expired token): keep
                # the original so the caller's fallback semantics hold.
                return url
            next_url = urljoin(current, location)
            if _is_google_redirect_hop(next_url):
                # Redirect infrastructure (relative Location, a second
                # vertexaisearch token, or a google.com/url wrapper): keep
                # following within the cap; redirect hosts must never be
                # stored as "publisher" citations.
                current = next_url
                continue
            if urlparse(next_url).scheme not in ("http", "https"):
                # A resolved citation is always http(s); any other scheme
                # keeps the original input.
                return url
            return next_url
        return url
    except Exception as exc:
        logger.debug("Gemini redirect resolve failed (%s): %s", url[:80], exc)
        return url


def _is_google_redirect_hop(url: str) -> bool:
    """True when a Location target is Google redirect infrastructure.

    Only the grounding endpoint itself and google.com/url-style wrappers
    qualify. Other Google-owned hosts (sites.google.com, play.google.com,
    support.google.com, ...) serve real publisher content that Gemini cites,
    so they must be returned as citations, not followed. Hostname comparison,
    not substring: a publisher URL merely mentioning the redirect host in its
    path is not a hop.
    """

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == GEMINI_REDIRECT_HOST:
        return True
    return host in ("google.com", "www.google.com") and parsed.path.startswith("/url")


def _resolve_citation_urls(raw_citations: List[str]) -> List[str]:
    """Resolve Gemini grounding-redirect citations in parallel, keeping order.

    Same-prompt dedup happens later in _build_prompt_result; we dedup keys
    here too so we don't pay HTTP cost for repeated redirects. Each unique
    URL is resolved exactly once; duplicates map to the same resolved value,
    and the output preserves raw_citations order and length.
    """
    if not raw_citations:
        return []
    unique_in_order: List[str] = []
    seen_raw: set = set()
    for c in raw_citations:
        if c not in seen_raw:
            seen_raw.add(c)
            unique_in_order.append(c)
    with ThreadPoolExecutor(max_workers=min(len(unique_in_order), 10)) as exe:
        resolved_map = dict(zip(
            unique_in_order,
            exe.map(_resolve_gemini_redirect, unique_in_order),
        ))
    return [resolved_map.get(c, c) for c in raw_citations]


def _maybe_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _iterable_items(value: Any) -> List[Any]:
    if value is None or isinstance(value, (str, bytes)):
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _gemini_usage_metadata(usage: Any) -> Dict[str, int]:
    """Extract JSON-safe Gemini token counters used for cost reviews."""
    if usage is None:
        return {}
    metadata: Dict[str, int] = {}
    for attr in (
        "prompt_token_count",
        "candidates_token_count",
        "total_token_count",
        "cached_content_token_count",
        "thoughts_token_count",
        "tool_use_prompt_token_count",
    ):
        value = _maybe_int(getattr(usage, attr, None))
        if value is not None:
            metadata[attr] = value
    return metadata


def _gemini_grounding_metadata(candidates: Any) -> Dict[str, Any]:
    """Count Gemini's search queries and grounding chunks for cost reviews.

    Only the counts: the query text and pages go in the search trace, which
    GEMINI_SEARCH_TRACE controls.
    """
    web_search_query_count = 0
    grounding_chunk_count = 0
    for cand in _iterable_items(candidates):
        gm = getattr(cand, "grounding_metadata", None)
        if not gm:
            continue
        web_search_query_count += len(_iterable_items(getattr(gm, "web_search_queries", None)))
        grounding_chunk_count += len(_iterable_items(getattr(gm, "grounding_chunks", None)))
    return {
        "web_search_query_count": web_search_query_count,
        "grounding_chunk_count": grounding_chunk_count,
    }


def _analyse_single_prompt_gemini(
    client,
    model: str,
    prompt: str,
    brand_name: str,
    url: str,
    domain: str,
    language: Optional[str] = None,
    country: Optional[str] = None,
) -> Dict[str, Any]:
    """Query Google Gemini with Search grounding and analyse the response.

    Uses google-genai SDK + GoogleSearch tool. Citations come back inside
    `candidates[0].grounding_metadata.grounding_chunks[*].web.uri` as Google
    redirect URLs (vertexaisearch.cloud.google.com/grounding-api-redirect/...);
    we resolve each in parallel via _resolve_gemini_redirect so brand/domain
    matching works on the canonical publisher URL.
    """
    from google.genai import types as genai_types

    t0 = time.monotonic()

    config_kwargs: Dict[str, Any] = {
        "tools": [genai_types.Tool(google_search=genai_types.GoogleSearch())],
    }
    i18n_prompt = build_i18n_system_prompt(language, country)
    if i18n_prompt:
        config_kwargs["system_instruction"] = i18n_prompt

    try:
        response = call_llm_with_retry(
            lambda: client.models.generate_content(
                model=model,
                contents=prompt,
                config=genai_types.GenerateContentConfig(**config_kwargs),
            ),
            label="Gemini Web Search AC",
        )
    except Exception as exc:
        logger.warning("Gemini web search failed for prompt '%s': %s", prompt[:60], exc)
        return _error_prompt_result(prompt, str(exc))

    elapsed = round(time.monotonic() - t0, 2)
    raw_text = getattr(response, "text", "") or ""

    raw_citations: List[str] = []
    for cand in (getattr(response, "candidates", None) or []):
        gm = getattr(cand, "grounding_metadata", None)
        if not gm:
            continue
        for chunk in (getattr(gm, "grounding_chunks", None) or []):
            web = getattr(chunk, "web", None)
            if web is None:
                continue
            uri = getattr(web, "uri", None)
            if uri:
                raw_citations.append(uri)

    citations = _resolve_citation_urls(raw_citations)
    if gemini_search_trace_enabled():
        search_trace = gemini_trace(
            getattr(response, "candidates", None),
            dict(zip(raw_citations, citations)),
        )
    else:
        search_trace = capture_off_trace()

    usage = getattr(response, "usage_metadata", None)
    tokens_used = getattr(usage, "total_token_count", 0) if usage else 0
    provider_metadata = {
        "provider": "google",
        "model": model,
        "usage": _gemini_usage_metadata(usage),
        "grounding": _gemini_grounding_metadata(getattr(response, "candidates", None)),
        "raw_citation_count": len(raw_citations),
        "resolved_citation_count": len(citations),
    }
    provider_metadata.update(
        _answered_model_metadata("gemini", model, getattr(response, "model_version", None))
    )

    return _build_prompt_result(
        prompt,
        raw_text,
        citations,
        brand_name,
        url,
        domain,
        tokens_used,
        elapsed,
        provider_metadata=provider_metadata,
        search_trace=search_trace,
    )


def _error_prompt_result(prompt: str, error: str) -> Dict[str, Any]:
    """Return error result for a failed prompt query."""
    return {
        "prompt": storable_text(prompt),
        "response_text": "",
        "citations": [],
        "body_mentions": {"brand_mentioned": False, "url_mentioned": False, "domain_mentioned": False},
        "citation_mentions": {"brand_mentioned": False, "url_mentioned": False, "domain_mentioned": False},
        "mentioned": False,
        "tokens_used": 0,
        "elapsed_seconds": 0,
        "error": storable_text(error),
    }


def _is_errored_result(r: Dict[str, Any]) -> bool:
    """Detect an upstream-failed prompt result.

    Mirrors the console's `acIsErrored()` (apps/console/src/App.vue) so the
    backend summary, frontend display, exports and alerts all agree on which
    prompts to exclude from rate math. A prompt is errored when either:
      - `error` is a non-empty string (set by `_error_prompt_result`), or
      - `response_text` is empty (defensive: catches any future code path that
        produces an empty response without populating `error`).
    """
    if not r:
        return False
    err = r.get("error")
    err_str = err.strip() if isinstance(err, str) else ""
    text = r.get("response_text") or ""
    return bool(err_str) or not text


def _build_prompt_result(
    prompt: str,
    raw_text: str,
    citations: List[str],
    brand_name: str,
    url: str,
    domain: str,
    tokens_used: int,
    elapsed: float,
    provider_metadata: Optional[Dict[str, Any]] = None,
    search_trace: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a standardized prompt result with mention analysis.

    ``search_trace`` is the web search the platform reported for this answer
    (see search_trace.py). Mention analysis uses only the answer text and its
    citations, never the trace.
    """
    # Answers and citations come from the provider: drop the characters that
    # cannot be saved before anything reads them (see storable.py).
    prompt = storable_text(prompt)
    raw_text = storable_text(raw_text)
    citations = [storable_text(citation) for citation in citations if isinstance(citation, str)]

    # Deduplicate citations up-front. Models sometimes footnote the same URL
    # multiple times for one prompt; collapsing here ensures the per-prompt
    # citation list shown to users is unique. Aggregate metrics
    # (mention_rate, brand_in_citations_count, etc.) are per-prompt booleans
    # and unaffected by this collapse.
    citations = _dedupe_citations(citations)

    # Analyse body text (free text, substring matching).
    # Strip inline citation patterns like `(domain.com)` or `[text](url)` first:
    # those are source attributions, not organic prose mentions, and are already
    # accounted for via the separate citations array. Original raw_text is kept
    # in the returned payload for display.
    body_analysis_text = _strip_inline_citations(raw_text)
    body_mentions = _detect_mentions(body_analysis_text, brand_name, url, domain)

    # Analyse citations:
    #   - brand_mentioned: case-insensitive URL-token match against citation URLs
    #     (catches lowercase URL slugs like /hoe-erk-doet-het/ without matching
    #     embedded substrings in domains like werkgever.example or bankperks.example)
    #   - url_mentioned / domain_mentioned: proper per-URL classification
    #     (Option B: mutually exclusive per-citation, aggregated per-prompt)
    brand_in_citations = _brand_in_citation_urls(citations, brand_name)
    url_classification = _classify_citation_urls(citations, url)
    citation_mentions = {
        "brand_mentioned": brand_in_citations,
        "url_mentioned": url_classification["url_mentioned"],
        "domain_mentioned": url_classification["domain_mentioned"],
    }

    mentioned = (
        body_mentions["brand_mentioned"]
        or body_mentions["url_mentioned"]
        or body_mentions["domain_mentioned"]
        or citation_mentions["url_mentioned"]
        or citation_mentions["domain_mentioned"]
    )

    result = {
        "prompt": prompt,
        "response_text": raw_text,
        "citations": citations,
        "body_mentions": body_mentions,
        "citation_mentions": citation_mentions,
        "mentioned": mentioned,
        "tokens_used": tokens_used,
        "elapsed_seconds": elapsed,
        "error": None,
    }
    if provider_metadata:
        result["provider_metadata"] = provider_metadata
    if search_trace is not None:
        result["search_trace"] = search_trace
    return result


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def query_citations(
    prompts: List[str],
    brand_name: str,
    url: str,
    platform: str = "perplexity",
    competitors: List[str] | None = None,
    language: Optional[str] = None,
    country: Optional[str] = None,
    models: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Query AI platform(s) for each prompt and analyse responses for brand mentions.

    Args:
        prompts:    List of search prompts to query
        brand_name: The brand/company name to look for
        url:        The page URL (used to derive domain)
        platform:   Single id ('perplexity'|'openai'|'grok'|'gemini'), CSV of
                    ids ('perplexity,grok,gemini'), or legacy 'all'
                    (= perplexity+openai).
        competitors: Optional list of competitor names to track
        language:   ISO 639-1 language code (e.g., "en", "nl", "de")
        country:    ISO 3166-1 alpha-2 country code (e.g., "US", "NL", "DE")
        models:     Optional per-platform model overrides keyed by canonical
                    platform id, e.g. {"openai": "gpt-6.1-sol"}. Platforms
                    without an entry resolve through the env var, then the
                    catalog default. Callers are expected to have validated ids
                    against the catalog (actions._normalize_models_map);
                    unknown platform keys here are ignored.

    Returns:
        Dict with keys: results (list), summary, model, total_tokens, error, platform
    """
    if not prompts:
        return _error_result("No prompts provided", platform)

    try:
        from openai import OpenAI
    except ImportError:
        return _error_result("openai package not installed", platform)

    competitors_list = [c.strip() for c in (competitors or []) if c.strip()]

    domain = _extract_domain(url)
    t0 = time.monotonic()

    platforms = _parse_platforms(platform)
    if not platforms:
        return _error_result(f"No valid platforms in spec: {platform!r}", platform)

    model_overrides = models or {}

    if len(platforms) == 1:
        result = _query_platform(
            OpenAI, prompts, brand_name, url, domain, platforms[0], language, country,
            model_override=model_overrides.get(platforms[0]),
        )
    else:
        # Dispatch each platform concurrently. Each _query_platform also fans
        # out per-prompt internally, so total in-flight = N_platforms * 5.
        results_by_platform: Dict[str, Dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=len(platforms)) as executor:
            futures = {
                executor.submit(
                    _query_platform, OpenAI, prompts, brand_name, url, domain, p,
                    language, country,
                    model_override=model_overrides.get(p),
                ): p
                for p in platforms
            }
            for fut in as_completed(futures):
                p = futures[fut]
                results_by_platform[p] = fut.result()
        # Preserve requested platform order in the merged output
        ordered = {p: results_by_platform[p] for p in platforms}
        result = _merge_platform_results(ordered, brand_name, url, domain, t0, platform)

    if competitors_list and result.get("results"):
        _add_competitor_analysis(result["results"], competitors_list)
        result["summary"] = _build_summary(result["results"], competitors_list)
        result["competitors"] = competitors_list

    return result


def _query_platform(
    OpenAI,
    prompts: List[str],
    brand_name: str,
    url: str,
    domain: str,
    platform: str,
    language: Optional[str] = None,
    country: Optional[str] = None,
    model_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Query a single platform (perplexity, openai, grok, or gemini).

    Model precedence: model_override (per-run selection, already validated
    upstream) > platform env var > catalog default. Slow catalog models can
    carry their own timeout (ModelOption.timeout_seconds), otherwise the
    platform default applies (AC_TIMEOUT_SECONDS / GEMINI_TIMEOUT_MS).
    """
    if platform == "perplexity":
        api_key = os.getenv(PERPLEXITY_API_KEY_ENV, "").strip()
        if not api_key:
            return _error_result(f"Missing {PERPLEXITY_API_KEY_ENV}", platform)
        model = model_override or _get_perplexity_model()
        client = OpenAI(
            api_key=api_key,
            base_url=PERPLEXITY_BASE_URL,
            timeout=timeout_seconds_for_model(platform, model) or _get_timeout(),
        )
        analyse_fn = _analyse_single_prompt_perplexity
    elif platform == "openai":
        api_key = os.getenv(OPENAI_API_KEY_ENV, "").strip()
        if not api_key:
            return _error_result(f"Missing {OPENAI_API_KEY_ENV}", platform)
        model = model_override or _get_openai_model()
        client = OpenAI(
            api_key=api_key,
            timeout=timeout_seconds_for_model(platform, model) or _get_timeout(),
        )
        analyse_fn = _analyse_single_prompt_openai
    elif platform == "grok":
        api_key = os.getenv(XAI_API_KEY_ENV, "").strip()
        if not api_key:
            return _error_result(f"Missing {XAI_API_KEY_ENV}", platform)
        model = model_override or _get_grok_model()
        client = OpenAI(
            api_key=api_key,
            base_url=XAI_BASE_URL,
            timeout=timeout_seconds_for_model(platform, model) or _get_timeout(),
        )
        analyse_fn = _analyse_single_prompt_grok
    elif platform == "gemini":
        api_key = os.getenv(GEMINI_API_KEY_ENV, "").strip()
        if not api_key:
            return _error_result(f"Missing {GEMINI_API_KEY_ENV}", platform)
        try:
            from google import genai as google_genai
        except ImportError:
            return _error_result("google-genai package not installed", platform)
        model = model_override or _get_gemini_model()
        # Grounded Gemini calls are heavier than plain generation. The timeout
        # is configurable so we can tune model upgrades without code changes.
        from google.genai import types as _genai_types
        model_timeout_s = timeout_seconds_for_model(platform, model)
        client = google_genai.Client(
            api_key=api_key,
            http_options=_genai_types.HttpOptions(
                timeout=(model_timeout_s * 1000) if model_timeout_s else _get_gemini_timeout_ms()
            ),
        )
        analyse_fn = _analyse_single_prompt_gemini
    else:
        return _error_result(f"Unknown platform: {platform}", platform)

    t0 = time.monotonic()

    # Run prompts in parallel for faster execution. Gemini Search grounding is
    # more deadline-sensitive, so it uses a lower configurable fanout.
    platform_worker_cap = _get_gemini_max_workers() if platform == "gemini" else 5
    max_workers = min(len(prompts), platform_worker_cap)
    prompt_results: Dict[int, Dict[str, Any]] = {}

    def process_prompt(idx: int, prompt: str) -> tuple[int, Dict[str, Any]]:
        result = analyse_fn(client, model, prompt, brand_name, url, domain, language, country)
        result["platform"] = platform
        return idx, result

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(process_prompt, i, p): i
            for i, p in enumerate(prompts)
        }
        for future in as_completed(futures):
            idx, result = future.result()
            prompt_results[idx] = result

    # Preserve original prompt order
    results = [prompt_results[i] for i in range(len(prompts))]
    total_tokens = sum(r.get("tokens_used", 0) for r in results)

    elapsed = round(time.monotonic() - t0, 2)
    summary = _build_summary(results)

    logger.info(
        "AC query (%s) complete: %d/%d mentioned (%d errored, brand=%s, url=%s) in %.2fs",
        platform,
        summary["mentioned_count"],
        summary["total_prompts"],
        summary.get("errored_count", 0),
        brand_name,
        url,
        elapsed,
    )

    return {
        "results": results,
        "summary": summary,
        "brand_name": brand_name,
        "url": url,
        "domain": domain,
        "model": model,
        "platform": platform,
        "total_tokens": total_tokens,
        "elapsed_seconds": elapsed,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "error": None,
    }


def _merge_platform_results(
    results_by_platform: Dict[str, Dict[str, Any]],
    brand_name: str,
    url: str,
    domain: str,
    t0: float,
    platform_spec: str,
) -> Dict[str, Any]:
    """Merge results from N platforms into a single response.

    `results_by_platform` is an ordered dict keyed by platform id; iteration
    order determines the order of `results` in the merged output.
    `platform_spec` is the original wire-format value ('all', single id, or
    CSV), preserved on the merged dict so callers can render it as-is.
    """
    all_results: List[Dict[str, Any]] = []
    total_tokens = 0
    errors: List[str] = []
    for pname, pres in results_by_platform.items():
        all_results.extend(pres.get("results", []))
        total_tokens += pres.get("total_tokens", 0)
        if pres.get("error"):
            errors.append(f"{pname}: {pres['error']}")

    elapsed = round(time.monotonic() - t0, 2)
    summary = _build_summary(all_results)

    return {
        "results": all_results,
        "summary": summary,
        "brand_name": brand_name,
        "url": url,
        "domain": domain,
        "model": "multiple",
        "platform": platform_spec,
        "total_tokens": total_tokens,
        "elapsed_seconds": elapsed,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "error": "; ".join(errors) if errors else None,
        # Each platform's block repeats its answers. The search trace is kept
        # once, on the answer in ``results`` above.
        "platform_results": {
            name: {**block, "results": [without_search_trace(item) for item in block.get("results") or []]}
            for name, block in results_by_platform.items()
        },
    }


def _is_whole_word_match(text: str, word: str) -> bool:
    """Backward-compatible wrapper for token-sequence mention matching."""
    return _contains_token_sequence(text, word)


def _detect_competitors_in_result(
    result: Dict[str, Any],
    competitors: List[str],
) -> Dict[str, Any]:
    """Detect which competitors are mentioned in a single prompt result.

    Uses word boundary matching for response body text, and URL-token matching
    for citation URLs so lowercase URL slugs can match competitor names without
    embedded substring false positives.
    """
    if not competitors:
        return {"mentioned": [], "in_body": [], "in_citations": []}

    # Strip inline citation patterns like `(acme.example)` or `[label](url)` from the
    # body before competitor detection. Word-boundary matching (\b) would otherwise
    # flag `Acme` inside `(acme.example)` as an in-body mention, double-counting with
    # the citations side. Citation URLs are matched separately with URL tokens.
    body_text = _strip_inline_citations(result.get("response_text") or "")
    citations = result.get("citations") or []

    mentioned = []
    in_body = []
    in_citations = []

    for comp in competitors:
        found_in_body = _is_whole_word_match(body_text, comp)
        found_in_citations = _brand_in_citation_urls(citations, comp)

        if found_in_body:
            in_body.append(comp)
        if found_in_citations:
            in_citations.append(comp)
        if found_in_body or found_in_citations:
            mentioned.append(comp)

    return {
        "mentioned": mentioned,
        "in_body": in_body,
        "in_citations": in_citations,
    }


def _add_competitor_analysis(
    results: List[Dict[str, Any]],
    competitors: List[str],
) -> None:
    """Add competitor mention analysis to each result (mutates in place)."""
    if not competitors:
        return

    for result in results:
        result["competitor_mentions"] = _detect_competitors_in_result(result, competitors)


def _build_summary(results: List[Dict[str, Any]], competitors: List[str] | None = None) -> Dict[str, Any]:
    """Build summary statistics from results.

    Errored prompts (provider 5xx, timeout, etc.; see `_is_errored_result`)
    are excluded from the rate denominator and breakdown counts because they
    reflect platform reliability, not brand visibility. Without this exclusion,
    a single transient Grok 503 would depress the mention rate as if the brand
    failed to be cited. The raw count of errored prompts is exposed via
    `errored_count` so consumers (UI, exports, alerts) can surface it.

    Schema:
      total_prompts:    successful prompts (denominator for mention_rate)
      mentioned_count:  successful prompts where the brand was mentioned
      mention_rate:     ceil(mentioned_count / total_prompts * 100), 0 if total==0
      errored_count:    upstream-failed prompts (not counted toward rate)
      attempted_count:  total prompts the user actually requested
                        (== total_prompts + errored_count)

    Mention rate uses `math.ceil` to match the frontend product rule
    (`deriveAcRate` in App.vue): even 6.1% reads as 7% so a single mention
    in many prompts isn't rounded down to 0%.
    """
    successful = [r for r in results if not _is_errored_result(r)]
    errored_count = len(results) - len(successful)
    total = len(successful)

    mentioned_count = sum(1 for r in successful if r.get("mentioned"))
    brand_in_body = sum(1 for r in successful if r.get("body_mentions", {}).get("brand_mentioned"))
    brand_in_citations = sum(1 for r in successful if r.get("citation_mentions", {}).get("brand_mentioned"))
    url_in_citations = sum(1 for r in successful if r.get("citation_mentions", {}).get("url_mentioned"))
    domain_in_citations = sum(1 for r in successful if r.get("citation_mentions", {}).get("domain_mentioned"))

    summary = {
        "total_prompts": total,
        "mentioned_count": mentioned_count,
        "mention_rate": math.ceil(mentioned_count / total * 100) if total > 0 else 0,
        "errored_count": errored_count,
        "attempted_count": len(results),
        "brand_in_body_count": brand_in_body,
        "brand_in_citations_count": brand_in_citations,
        "url_in_citations_count": url_in_citations,
        "domain_in_citations_count": domain_in_citations,
    }

    # Competitor stats: aggregated over successful prompts only, for the same
    # reason as mention_rate. Errored prompts have no competitor_mentions data
    # anyway (see `_error_prompt_result`), so this is also defensive.
    if competitors:
        competitor_stats: Dict[str, Dict[str, int]] = {}
        for comp in competitors:
            competitor_stats[comp] = {"total_mentions": 0, "in_body": 0, "in_citations": 0}

        for result in successful:
            comp_mentions = result.get("competitor_mentions", {})
            for comp in comp_mentions.get("in_body", []):
                if comp in competitor_stats:
                    competitor_stats[comp]["in_body"] += 1
                    competitor_stats[comp]["total_mentions"] += 1
            for comp in comp_mentions.get("in_citations", []):
                if comp in competitor_stats:
                    competitor_stats[comp]["in_citations"] += 1
                    # Only increment total if not already counted from body
                    if comp not in comp_mentions.get("in_body", []):
                        competitor_stats[comp]["total_mentions"] += 1

        summary["competitor_stats"] = competitor_stats
        summary["competitors_tracked"] = competitors

    return summary


def _error_result(message: str, platform: str = "perplexity") -> Dict[str, Any]:
    logger.warning("AC query error (%s): %s", platform, message)
    return {
        "results": [],
        "summary": {
            "total_prompts": 0,
            "mentioned_count": 0,
            "mention_rate": 0,
            "errored_count": 0,
            "attempted_count": 0,
            "brand_in_body_count": 0,
            "brand_in_citations_count": 0,
            "url_in_citations_count": 0,
            "domain_in_citations_count": 0,
        },
        "brand_name": "",
        "url": "",
        "domain": "",
        "model": "",
        "platform": platform,
        "total_tokens": 0,
        "elapsed_seconds": 0,
        "analysis_date": datetime.now(timezone.utc).isoformat(),
        "error": message,
    }
