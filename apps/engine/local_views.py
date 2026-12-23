"""Response shapes for Sleepwalker local mode.

These pure functions build the same payloads the engine's internal MCP
endpoints return, so every MCP tool reads identical shapes whether it talks
to the engine or to the local backend. They are ported from engine_service.py
(which cannot be imported without its server configuration) and keep the same
names. tests/test_local_backend.py compares them with the engine versions, so
a change on either side shows up as a failing test.

Credit fields keep their shape and read "0.00": local mode does not meter
usage. Nothing here touches storage, the network or an AI provider.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from sleepwalker.ac_query import _build_summary, _is_errored_result
from sleepwalker.search_trace import normalize_search_trace, without_search_trace, without_source_lists


CI_ANALYSIS_DEPTH_SCORE = "score"
CI_ANALYSIS_DEPTH_FULL = "full"
SUPPORTED_CI_ANALYSIS_DEPTHS = {CI_ANALYSIS_DEPTH_SCORE, CI_ANALYSIS_DEPTH_FULL}


class PromptResultNotFound(LookupError):
    """No prompt result matches the requested index or platform."""


# ---------------------------------------------------------------------------
# Response models (same fields and defaults as the engine's)
# ---------------------------------------------------------------------------


class ContentRunCreateResponse(BaseModel):
    action_decision_id: str
    run_id: str
    status: str
    estimated_credits: str
    analysis_depth: str


class ContentRunListItem(BaseModel):
    run_id: str
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    language: str
    country: str
    analysis_depth: str
    overall_score: Optional[int] = None
    overall_band: Optional[str] = None
    estimated_credits: str
    settled_credits: str
    explanation: Optional[str] = None


class ContentRunListResponse(BaseModel):
    runs: List[ContentRunListItem] = Field(default_factory=list)
    limit: int
    has_more: bool = False
    next_starting_after: Optional[str] = None


class ContentRunStatusResponse(ContentRunListItem):
    action_decision_id: Optional[str] = None
    test_id: Optional[str] = None
    ca_result: Optional[Dict[str, Any]] = None


class VisibilityRunCreateResponse(BaseModel):
    action_decision_id: str
    run_id: str
    status: str
    estimated_credits: str
    reserved_credits: str = "0.00"
    probe_count: int
    queued_probe_count: int = 0
    skipped_probe_count: int = 0
    skipped_reason: Optional[str] = None
    prompt_count: int
    platform_count: int


class VisibilityRunStatusResponse(BaseModel):
    run_id: str
    action_decision_id: Optional[str] = None
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    target_entity: str
    language: str
    country: str
    requested_probe_count: int
    queued_probe_count: int
    running_probe_count: int
    succeeded_probe_count: int
    errored_probe_count: int
    cancelled_probe_count: int
    estimated_credits: str
    reserved_credits: str
    settled_credits: str
    summary: Dict[str, Any] = Field(default_factory=dict)
    ca_result: Optional[Dict[str, Any]] = None
    probes: List[Dict[str, Any]] = Field(default_factory=list)


class VisibilityRunCancelResponse(BaseModel):
    run_id: str
    status: str
    already_terminal: bool = False
    cancelled_now: int = 0
    queued_probe_count: int = 0
    running_probe_count: int = 0
    succeeded_probe_count: int = 0
    errored_probe_count: int = 0
    cancelled_probe_count: int = 0
    settled_credits: str = "0.00"
    released_credits: str = "0.00"
    billing_pending: bool = False


class VisibilityRunListItem(BaseModel):
    run_id: str
    status: str
    source: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    url: str
    target_entity: str
    language: str
    country: str
    requested_probe_count: int
    queued_probe_count: int
    running_probe_count: int
    succeeded_probe_count: int
    errored_probe_count: int
    cancelled_probe_count: int
    estimated_credits: str
    settled_credits: str
    summary: Dict[str, Any] = Field(default_factory=dict)


class VisibilityRunListResponse(BaseModel):
    runs: List[VisibilityRunListItem] = Field(default_factory=list)
    limit: int
    has_more: bool = False
    next_starting_after: Optional[str] = None


def _response_model_dict(value: Any) -> Dict[str, Any]:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return dict(value)


# ---------------------------------------------------------------------------
# Small value helpers
# ---------------------------------------------------------------------------


def _mcp_text(value: Any) -> str:
    return "" if value is None else str(value)


def _mcp_test_type_label(test_type: Any) -> str:
    value = _mcp_text(test_type)
    if value == "ai_citations":
        return "AI Visibility"
    if value == "content_intelligence":
        return "Content Intelligence"
    return value or "Unknown"


def _mcp_string_list(value: Any) -> List[str]:
    return [_mcp_text(item) for item in value] if isinstance(value, list) else []


def _mcp_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_rows(value: Any) -> List[Dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def _credit_text(_value: Any = None) -> str:
    """Credit fields keep their place in every shape and always read 0.00."""

    return "0.00"


def _visibility_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _visibility_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _mcp_excerpt(value: Any, *, max_chars: int = 600) -> str:
    text = _mcp_text(value).strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "…"


def _mcp_score_number(value: Any) -> Any:
    if isinstance(value, dict):
        return value.get("score")
    return value


def _mcp_score_verdict(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        return value.get("verdict")
    return None


def _mcp_score_delta(current: Any, previous: Any) -> Optional[int]:
    try:
        if current is None or previous is None:
            return None
        return int(current) - int(previous)
    except (TypeError, ValueError):
        return None


def _mcp_slice_text(value: Any, *, offset: int, max_chars: int) -> Dict[str, Any]:
    text = _mcp_text(value)
    safe_offset = max(0, min(offset, len(text)))
    safe_max = max(1, min(max_chars, 25000))
    end = min(len(text), safe_offset + safe_max)
    return {
        "response_text": text[safe_offset:end],
        "response_text_offset": safe_offset,
        "response_text_chars": len(text),
        "response_text_truncated": end < len(text),
        "next_offset": end if end < len(text) else None,
    }


def _slice_content_view(content_view: str, *, offset: int, max_chars: int) -> Dict[str, Any]:
    safe_offset = max(0, min(offset, len(content_view)))
    safe_max = max(1, min(max_chars, 25000))
    end = min(len(content_view), safe_offset + safe_max)
    return {
        "content_view": content_view[safe_offset:end],
        "content_view_offset": safe_offset,
        "content_view_chars": len(content_view),
        "content_view_truncated": end < len(content_view),
        "next_offset": end if end < len(content_view) else None,
    }


def _mcp_url_lookup_keys(url: Any) -> set[str]:
    """Return conservative URL keys for exact/trailing-slash/www lookup."""

    raw = _mcp_text(url).strip()
    if not raw:
        return set()
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parsed = urlsplit(candidate)
    except Exception:
        return {raw.rstrip("/").lower()}
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "/").rstrip("/") or "/"
    key = f"{host}{path}".lower()
    keys = {key}
    if host.startswith("www."):
        keys.add(f"{host[4:]}{path}".lower())
    elif host:
        keys.add(f"www.{host}{path}".lower())
    return keys


# ---------------------------------------------------------------------------
# AI Visibility summaries and rollups
# ---------------------------------------------------------------------------


def _classify_ac_visibility_band(score: int) -> str:
    """Map an AI Visibility mention-rate score to the shared band vocabulary."""
    if score >= 75:
        return "Strong"
    if score >= 50:
        return "Good"
    if score >= 25:
        return "Average"
    if score >= 10:
        return "Weak"
    return "Critical"


def _derive_ac_rollup(ca_result: Dict[str, Any]) -> tuple[Optional[int], Optional[str]]:
    """Return the score/band rollup for an AI Visibility result.

    The score is the mention rate across successful probes. All-errored runs
    stay unscored so provider failures do not look like 0% visibility.
    """
    if not isinstance(ca_result, dict):
        return None, None

    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    if results:
        summary = _build_summary(results, [])
    else:
        summary = _mcp_dict(ca_result.get("summary"))

    try:
        successful_count = int(summary.get("total_prompts") or 0)
    except (TypeError, ValueError):
        return None, None

    if successful_count <= 0:
        return None, None

    try:
        score = int(summary.get("mention_rate"))
    except (TypeError, ValueError):
        return None, None
    score = max(0, min(100, score))
    return score, _classify_ac_visibility_band(score)


def _ac_summary_with_rollup(
    results: List[Dict[str, Any]],
    competitors: Optional[List[str]] = None,
) -> Dict[str, Any]:
    summary = _build_summary(results, competitors or [])
    score, band = _derive_ac_rollup({"results": results, "summary": summary})
    if score is not None:
        summary["overall_score"] = score
        summary["overall_band"] = band
    return summary


def _mcp_mention_types(result: Dict[str, Any]) -> List[str]:
    body = _mcp_dict(result.get("body_mentions"))
    citation = _mcp_dict(result.get("citation_mentions"))
    labels: List[str] = []
    if body.get("brand_mentioned"):
        labels.append("Brand in body")
    if citation.get("brand_mentioned"):
        labels.append("Brand in citations")
    if body.get("url_mentioned"):
        labels.append("URL in body")
    if citation.get("url_mentioned"):
        labels.append("Exact URL in citations")
    if body.get("domain_mentioned"):
        labels.append("Domain in body")
    if citation.get("domain_mentioned"):
        labels.append("Domain in citations")
    return labels


def _mcp_domain_counts(results: List[Dict[str, Any]], *, max_items: int = 10) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    for result in results:
        for citation in _mcp_string_list(result.get("citations")):
            try:
                domain = urlsplit(str(citation)).hostname or ""
            except Exception:
                domain = ""
            domain = domain.removeprefix("www.")
            if domain:
                counts[domain] = counts.get(domain, 0) + 1
    return [
        {"domain": domain, "count": count}
        for domain, count in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:max_items]
    ]


def _mcp_competitor_mentions(results: List[Dict[str, Any]], competitors: List[str]) -> List[Dict[str, Any]]:
    stats = {name: {"name": name, "total_mentions": 0, "in_body": 0, "in_citations": 0} for name in competitors}
    for result in results:
        mentions = _mcp_dict(result.get("competitor_mentions"))
        in_body = _mcp_string_list(mentions.get("in_body"))
        in_citations = _mcp_string_list(mentions.get("in_citations"))
        for name in in_body:
            if name in stats:
                stats[name]["in_body"] += 1
                stats[name]["total_mentions"] += 1
        for name in in_citations:
            if name in stats:
                stats[name]["in_citations"] += 1
                if name not in in_body:
                    stats[name]["total_mentions"] += 1
    return sorted(stats.values(), key=lambda item: item["total_mentions"], reverse=True)


def _mcp_platform_rates(results: List[Dict[str, Any]]) -> Dict[str, int]:
    """The mention rate of each platform that answered. One that only failed has none."""

    rates: Dict[str, int] = {}
    for platform in sorted({_mcp_text(item.get("platform") or "unknown") for item in results}):
        platform_results = [item for item in results if _mcp_text(item.get("platform") or "unknown") == platform]
        summary = _ac_summary_with_rollup(platform_results)
        if summary.get("total_prompts"):
            rates[platform] = int(summary.get("mention_rate") or 0)
    return rates


def _mcp_visibility_metrics(summary: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "mention_rate": summary.get("mention_rate"),
        "overall_score": summary.get("overall_score"),
        "overall_band": summary.get("overall_band"),
        "mentioned_count": summary.get("mentioned_count"),
        "total_prompts": summary.get("total_prompts"),
        "attempted_count": summary.get("attempted_count"),
        "errored_count": summary.get("errored_count"),
        "brand_in_body_count": summary.get("brand_in_body_count"),
        "brand_in_citations_count": summary.get("brand_in_citations_count"),
        "exact_url_in_citations_count": summary.get("url_in_citations_count"),
        "domain_in_citations_count": summary.get("domain_in_citations_count"),
    }


def _mcp_ci_summary_values(run: Dict[str, Any]) -> Dict[str, Any]:
    ca_result = _mcp_dict(run.get("ca_result"))
    scores = _mcp_dict(ca_result.get("scores"))
    trends_data = _mcp_dict(ca_result.get("trends"))
    prompt_gaps = [
        _mcp_text(item.get("gap"))
        for item in (ca_result.get("prompt_satisfaction") or [])
        if isinstance(item, dict) and item.get("gap")
    ]
    trend_gaps = [
        _mcp_text(item.get("gap"))
        for item in (scores.get("trend_scores") or [])
        if isinstance(item, dict) and item.get("gap")
    ]
    new_trends = [
        item for item in (_mcp_dict(ca_result.get("delta")).get("new_meaningful_trends") or [])
        if isinstance(item, dict)
    ]
    return {
        "overall_score": run.get("overall_score") if run.get("overall_score") is not None else scores.get("overall_score"),
        "overall_band": run.get("overall_band") or scores.get("overall_band"),
        "page_type": scores.get("page_type"),
        "industry": trends_data.get("industry"),
        "content_depth_score": _mcp_score_number(scores.get("sufficiency")),
        "content_depth_verdict": _mcp_score_verdict(scores.get("sufficiency")),
        "freshness_score": _mcp_score_number(scores.get("freshness")),
        "top_recommendations": _mcp_string_list(scores.get("top_recommendations"))[:3],
        "top_gaps": (prompt_gaps + trend_gaps)[:3],
        "new_meaningful_trends_count": len(new_trends),
    }


def _mcp_ac_summary_values(run: Dict[str, Any], test: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ca_result = _mcp_dict(run.get("ca_result"))
    results = [item for item in (ca_result.get("results") or []) if isinstance(item, dict)]
    summary = _ac_summary_with_rollup(results) if results else _mcp_dict(ca_result.get("summary"))
    if summary.get("errored_count") and not summary.get("total_prompts"):
        # Every question failed, so nothing was measured: no rate, instead of 0%.
        summary = {**summary, "mention_rate": None}
    derived_score, derived_band = _derive_ac_rollup(ca_result)
    overall_score = run.get("overall_score") if run.get("overall_score") is not None else derived_score
    overall_band = run.get("overall_band") or derived_band
    test_competitors = _mcp_string_list((test or {}).get("competitors"))
    competitors = _mcp_string_list(
        ca_result.get("competitors") or _mcp_dict(ca_result.get("summary")).get("competitors_tracked") or test_competitors
    )
    top_domains = _mcp_domain_counts(results, max_items=10)
    competitor_mentions = _mcp_competitor_mentions(results, competitors)
    return {
        "competitors": competitors,
        "mention_rate": summary.get("mention_rate"),
        "overall_score": overall_score,
        "overall_band": overall_band,
        "platform_rates": _mcp_platform_rates(results),
        "errored_count": summary.get("errored_count"),
        "attempted_count": summary.get("attempted_count"),
        "mentioned_count": summary.get("mentioned_count"),
        "total_prompts": summary.get("total_prompts"),
        "brand_in_body_count": summary.get("brand_in_body_count"),
        "brand_in_citations_count": summary.get("brand_in_citations_count"),
        "exact_url_in_citations_count": summary.get("url_in_citations_count"),
        "domain_in_citations_count": summary.get("domain_in_citations_count"),
        "visibility_metrics": _mcp_visibility_metrics(summary),
        "top_competitor": _mcp_text(competitor_mentions[0].get("name")) if competitor_mentions and competitor_mentions[0].get("total_mentions") else None,
        "competitor_mentions_top_10": competitor_mentions[:10],
        "top_cited_domains": top_domains,
    }


def _build_mcp_run_summary(run: Dict[str, Any], test: Dict[str, Any], previous_run: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    test_type = _mcp_text(test.get("test_type"))
    base = {
        "run_id": run.get("id"),
        "test_id": run.get("test_id"),
        "test_name": test.get("name"),
        "test_type": test_type,
        "test_type_label": _mcp_test_type_label(test_type),
        "brand_name": test.get("brand_name"),
        "ai_platforms": test.get("ai_platforms"),
        "competitors": _mcp_string_list(test.get("competitors")),
        "language": test.get("language"),
        "country": test.get("country"),
        "url": run.get("url") or test.get("url"),
        "status": run.get("status"),
        "created_at": run.get("created_at"),
        "previous_run_id": previous_run.get("id") if previous_run else None,
        "has_full_result": isinstance(run.get("ca_result"), dict) and bool(run.get("ca_result")),
        "meaningful_change": False,
        "meaningful_change_reasons": [],
    }

    reasons: List[str] = []
    if test_type == "ai_citations":
        current = _mcp_ac_summary_values(run, test)
        previous = _mcp_ac_summary_values(previous_run, test) if previous_run else {}
        delta = _mcp_score_delta(current.get("mention_rate"), previous.get("mention_rate"))
        platform_deltas: Dict[str, int] = {}
        previous_platforms = previous.get("platform_rates") if isinstance(previous.get("platform_rates"), dict) else {}
        for platform, rate in current.get("platform_rates", {}).items():
            if platform in previous_platforms:
                platform_delta = _mcp_score_delta(rate, previous_platforms.get(platform))
                if platform_delta is not None:
                    platform_deltas[platform] = platform_delta
                    if previous_platforms.get(platform) and rate == 0:
                        reasons.append(f"{platform} visibility dropped to 0")
                    if previous_platforms.get(platform) == 0 and rate > 0:
                        reasons.append(f"{platform} visibility recovered from 0")
        if delta is not None and abs(delta) >= 10:
            reasons.append(f"mention rate changed by {delta:+d} points")
        # No delta: this is the first run, or one of the two runs got no answers.
        if delta is not None and current.get("top_competitor") != previous.get("top_competitor"):
            reasons.append("top competitor changed")
        attempted = int(current.get("attempted_count") or 0)
        errored = int(current.get("errored_count") or 0)
        if attempted and errored >= max(2, attempted // 2):
            reasons.append("high provider error count")
        base.update(current)
        base.update({"delta_mention_rate": delta, "platform_deltas": platform_deltas})

    elif test_type == "content_intelligence":
        current = _mcp_ci_summary_values(run)
        # Runs scored by different extraction engines are not comparable, so
        # the comparison is suppressed instead of reported as a change.
        comparable_previous = previous_run
        if previous_run:
            curr_engine = _mcp_dict(run.get("ca_result")).get("extraction_engine")
            prev_engine = _mcp_dict(previous_run.get("ca_result")).get("extraction_engine")
            if curr_engine and prev_engine != curr_engine:
                comparable_previous = None
                base["baseline_reset"] = True
        previous = _mcp_ci_summary_values(comparable_previous) if comparable_previous else {}
        delta = _mcp_score_delta(current.get("overall_score"), previous.get("overall_score"))
        if delta is not None and abs(delta) >= 10:
            reasons.append(f"overall score changed by {delta:+d} points")
        # No delta: this is the first run, or one of the two runs got no score.
        band_changed = delta is not None and current.get("overall_band") != previous.get("overall_band")
        if band_changed:
            reasons.append("overall band changed")
        if delta is not None and int(current.get("new_meaningful_trends_count") or 0) > 0:
            reasons.append("new meaningful trends detected")
        if _mcp_text(current.get("overall_band")).lower() in {"weak", "critical", "poor"}:
            reasons.append("overall band needs attention")
        base.update(current)
        base.update({
            "delta_overall_score": delta,
            "band_changed": band_changed,
        })

    base["meaningful_change"] = bool(reasons)
    base["meaningful_change_reasons"] = reasons
    return base


# ---------------------------------------------------------------------------
# AI Visibility run results
# ---------------------------------------------------------------------------


def _visibility_elapsed_seconds(row: Dict[str, Any]) -> float:
    metadata = _mcp_dict(row.get("provider_metadata"))
    if metadata.get("elapsed_seconds") is not None:
        return _visibility_float(metadata.get("elapsed_seconds"))
    latency_ms = row.get("latency_ms")
    if latency_ms is not None:
        return round(_visibility_float(latency_ms) / 1000, 3)
    return 0.0


def _visibility_domain(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except Exception:
        return ""


def _visibility_result_sort_key(row: Dict[str, Any]) -> tuple:
    ordinal = row.get("ordinal")
    return (
        _visibility_int(ordinal, 999999) if ordinal is not None else 999999,
        _mcp_text(row.get("platform") or "unknown"),
        _mcp_text(row.get("prompt")),
        _mcp_text(row.get("probe_id") or row.get("id")),
    )


def _visibility_result_to_ac_result(row: Dict[str, Any]) -> Dict[str, Any]:
    error = _mcp_text(row.get("error_message") or row.get("error")).strip()
    response_text = _mcp_text(row.get("response_text"))
    result = {
        "prompt": _mcp_text(row.get("prompt")),
        "response_text": response_text,
        "citations": _mcp_string_list(row.get("citations")),
        "body_mentions": _mcp_dict(row.get("body_mentions")),
        "citation_mentions": _mcp_dict(row.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(row.get("competitor_mentions")),
        "mentioned": bool(row.get("mentioned")),
        "tokens_used": _visibility_int(row.get("tokens_used")),
        "elapsed_seconds": _visibility_elapsed_seconds(row),
        "error": error or None,
        "platform": _mcp_text(row.get("platform") or "unknown"),
    }
    if row.get("model"):
        result["model"] = row.get("model")
    if row.get("probe_id"):
        result["visibility_probe_id"] = row.get("probe_id")
    search_trace = normalize_search_trace(_mcp_dict(row.get("provider_metadata")).get("search_trace"))
    if search_trace is not None:
        result["search_trace"] = search_trace
    return result


def _visibility_platform_result(
    *,
    platform: str,
    results: List[Dict[str, Any]],
    run: Dict[str, Any],
    competitors: List[str],
    analysis_date: str,
) -> Dict[str, Any]:
    models = sorted({_mcp_text(item.get("model")) for item in results if item.get("model")})
    errors = [
        _mcp_text(item.get("error")).strip()
        for item in results
        if _mcp_text(item.get("error")).strip()
    ]
    all_errored = bool(results) and all(_is_errored_result(item) for item in results)
    return {
        "results": results,
        "summary": _ac_summary_with_rollup(results, competitors),
        "brand_name": _mcp_text(run.get("target_entity")),
        "url": _mcp_text(run.get("url")),
        "domain": _visibility_domain(_mcp_text(run.get("url"))),
        "model": models[0] if len(models) == 1 else ("multiple" if models else ""),
        "platform": platform,
        "total_tokens": sum(_visibility_int(item.get("tokens_used")) for item in results),
        "elapsed_seconds": round(sum(_visibility_float(item.get("elapsed_seconds")) for item in results), 3),
        "analysis_date": analysis_date,
        "error": "; ".join(errors) if all_errored and errors else None,
    }


def _build_visibility_ca_result(
    run: Dict[str, Any],
    probe_result_rows: List[Dict[str, Any]],
    *,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Build the AI Visibility result shape from normalized probe result rows.

    results_offset and results_limit page the results and platform_results
    lists. The summary, totals and error rollup always describe the full run.
    """

    rows = sorted(
        [row for row in probe_result_rows if isinstance(row, dict)],
        key=_visibility_result_sort_key,
    )
    all_results = [_visibility_result_to_ac_result(row) for row in rows]
    competitors = _mcp_string_list(run.get("competitors"))
    analysis_date = _mcp_text(
        run.get("completed_at")
        or run.get("updated_at")
        or run.get("created_at")
        or datetime.now(timezone.utc).isoformat()
    )
    safe_offset = max(0, int(results_offset or 0))
    results = all_results[safe_offset:]
    if results_limit is not None:
        results = results[: max(1, int(results_limit))]

    platforms: List[str] = []
    for result in results:
        platform = _mcp_text(result.get("platform") or "unknown")
        if platform not in platforms:
            platforms.append(platform)

    # Each platform's block repeats its answers. The search trace is kept once,
    # on the answer in ``results``.
    platform_results = {
        platform: _visibility_platform_result(
            platform=platform,
            results=[
                without_search_trace(item)
                for item in results
                if _mcp_text(item.get("platform") or "unknown") == platform
            ],
            run=run,
            competitors=competitors,
            analysis_date=analysis_date,
        )
        for platform in platforms
    }
    errors = [
        _mcp_text(item.get("error")).strip()
        for item in all_results
        if _mcp_text(item.get("error")).strip()
    ]
    all_errored = bool(all_results) and all(_is_errored_result(item) for item in all_results)
    model_values = sorted({_mcp_text(item.get("model")) for item in all_results if item.get("model")})
    summary = _ac_summary_with_rollup(all_results, competitors)
    all_platforms: List[str] = []
    for result in all_results:
        platform = _mcp_text(result.get("platform") or "unknown")
        if platform not in all_platforms:
            all_platforms.append(platform)
    return {
        "results": results,
        "results_total": len(all_results),
        "results_offset": safe_offset,
        "results_returned": len(results),
        "summary": summary,
        "brand_name": _mcp_text(run.get("target_entity")),
        "url": _mcp_text(run.get("url")),
        "domain": _visibility_domain(_mcp_text(run.get("url"))),
        "model": model_values[0] if len(model_values) == 1 else ("multiple" if model_values else ""),
        "platform": ",".join(all_platforms),
        "total_tokens": sum(_visibility_int(item.get("tokens_used")) for item in all_results),
        "elapsed_seconds": round(sum(_visibility_float(item.get("elapsed_seconds")) for item in all_results), 3),
        "analysis_date": analysis_date,
        "error": "; ".join(errors) if all_errored and errors else None,
        "platform_results": platform_results,
        "competitors": competitors,
        "visibility_run_id": run.get("id"),
    }


def _merge_visibility_result_probe_metadata(
    probe_rows: List[Dict[str, Any]],
    result_rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    probe_meta = {
        row.get("id"): row
        for row in probe_rows
        if isinstance(row, dict) and row.get("id")
    }
    merged: List[Dict[str, Any]] = []
    for row in _as_rows(result_rows):
        copied = dict(row)
        probe = probe_meta.get(copied.get("probe_id")) or {}
        copied.setdefault("ordinal", probe.get("ordinal"))
        copied.setdefault("prompt", probe.get("prompt"))
        copied.setdefault("platform", probe.get("platform"))
        copied.setdefault("model", probe.get("model"))
        copied.setdefault("language", probe.get("language"))
        copied.setdefault("country", probe.get("country"))
        copied.setdefault("target_entity", probe.get("target_entity"))
        copied.setdefault("target_url", probe.get("target_url"))
        merged.append(copied)
    return merged


def _visibility_credit_text(value: Any) -> str:
    return _credit_text(value)


def _visibility_probe_status_payload(
    probe: Dict[str, Any],
    result_by_probe_id: Dict[Any, Dict[str, Any]],
) -> Dict[str, Any]:
    result = result_by_probe_id.get(probe.get("id")) or {}
    payload = {
        "id": probe.get("id"),
        "ordinal": _visibility_int(probe.get("ordinal")),
        "prompt": _mcp_text(probe.get("prompt")),
        "platform": _mcp_text(probe.get("platform") or "unknown"),
        "model": probe.get("model"),
        "status": _mcp_text(probe.get("status") or "queued"),
        "language": _mcp_text(probe.get("language") or "en"),
        "country": _mcp_text(probe.get("country") or "US"),
        "target_entity": _mcp_text(probe.get("target_entity")),
        "target_url": _mcp_text(probe.get("target_url")),
        "attempt_count": _visibility_int(probe.get("attempt_count")),
        "worker_id": probe.get("worker_id"),
        "lease_expires_at": probe.get("lease_expires_at"),
        "started_at": probe.get("started_at"),
        "completed_at": probe.get("completed_at"),
        "reserved_credits": _visibility_credit_text(probe.get("reserved_credits")),
        "settled_credits": _visibility_credit_text(probe.get("settled_credits")),
        "error_code": probe.get("error_code") or result.get("error_code"),
        "error_message": probe.get("error_message") or result.get("error_message"),
    }
    if result:
        payload["result"] = {
            "mentioned": bool(result.get("mentioned")),
            "citation_count": len(_mcp_string_list(result.get("citations"))),
            "tokens_used": _visibility_int(result.get("tokens_used")),
            "latency_ms": result.get("latency_ms"),
            "response_excerpt": _mcp_excerpt(result.get("response_excerpt") or result.get("response_text")),
        }
    return payload


def _visibility_summary_with_rollup(
    row: Dict[str, Any],
    *,
    ca_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    summary = dict(_mcp_dict(row.get("summary")))
    if summary.get("overall_score") is not None and summary.get("overall_band"):
        return summary

    score = None
    band = None
    if isinstance(ca_result, dict):
        score, band = _derive_ac_rollup(ca_result)
    if score is None:
        score, band = _derive_ac_rollup({"summary": summary})
    if score is None and summary.get("mention_rate") is not None:
        # A compact summary without total_prompts still has a safe score when
        # the row reports successful probes.
        succeeded = _visibility_int(row.get("succeeded_probe_count"))
        if succeeded > 0:
            try:
                score = max(0, min(100, int(summary.get("mention_rate"))))
                band = _classify_ac_visibility_band(score)
            except (TypeError, ValueError):
                score = None
                band = None
    if score is not None:
        summary["overall_score"] = summary.get("overall_score") if summary.get("overall_score") is not None else score
        summary["overall_band"] = summary.get("overall_band") or band
    return summary


def _visibility_run_status_response(
    run: Dict[str, Any],
    *,
    probes: Optional[List[Dict[str, Any]]] = None,
    results: Optional[List[Dict[str, Any]]] = None,
    include_results: bool = False,
    results_offset: int = 0,
    results_limit: Optional[int] = None,
) -> VisibilityRunStatusResponse:
    result_by_probe_id = {
        row.get("probe_id"): row
        for row in (results or [])
        if isinstance(row, dict) and row.get("probe_id")
    }
    compact_probes = [
        _visibility_probe_status_payload(probe, result_by_probe_id)
        for probe in sorted((probes or []), key=_visibility_result_sort_key)
    ]
    ca_result = run.get("compatibility_ca_result") if include_results else None
    if include_results and not isinstance(ca_result, dict):
        merged_results = _merge_visibility_result_probe_metadata(
            probes or [],
            results or [],
        )
        ca_result = _build_visibility_ca_result(
            run,
            merged_results,
            results_offset=results_offset,
            results_limit=results_limit,
        )
    summary = _visibility_summary_with_rollup(run, ca_result=ca_result)
    if isinstance(ca_result, dict):
        ca_summary = _mcp_dict(ca_result.get("summary"))
        score = summary.get("overall_score")
        band = summary.get("overall_band")
        if score is not None:
            ca_result["summary"] = {
                **ca_summary,
                "overall_score": ca_summary.get("overall_score") if ca_summary.get("overall_score") is not None else score,
                "overall_band": ca_summary.get("overall_band") or band,
            }
    return VisibilityRunStatusResponse(
        run_id=_mcp_text(run.get("id")),
        action_decision_id=run.get("action_decision_id"),
        status=_mcp_text(run.get("status") or "queued"),
        source=run.get("source"),
        created_at=run.get("created_at"),
        started_at=run.get("started_at"),
        completed_at=run.get("completed_at"),
        url=_mcp_text(run.get("url")),
        target_entity=_mcp_text(run.get("target_entity")),
        language=_mcp_text(run.get("language") or "en"),
        country=_mcp_text(run.get("country") or "US"),
        requested_probe_count=_visibility_int(run.get("requested_probe_count")),
        queued_probe_count=_visibility_int(run.get("queued_probe_count")),
        running_probe_count=_visibility_int(run.get("running_probe_count")),
        succeeded_probe_count=_visibility_int(run.get("succeeded_probe_count")),
        errored_probe_count=_visibility_int(run.get("errored_probe_count")),
        cancelled_probe_count=_visibility_int(run.get("cancelled_probe_count")),
        estimated_credits=_visibility_credit_text(run.get("estimated_credits")),
        reserved_credits=_visibility_credit_text(run.get("reserved_credits")),
        settled_credits=_visibility_credit_text(run.get("settled_credits")),
        summary=summary,
        ca_result=ca_result if isinstance(ca_result, dict) else None,
        probes=compact_probes,
    )


def _visibility_run_list_item(row: Dict[str, Any]) -> VisibilityRunListItem:
    return VisibilityRunListItem(
        run_id=_mcp_text(row.get("id")),
        status=_mcp_text(row.get("status") or "queued"),
        source=row.get("source"),
        created_at=row.get("created_at"),
        started_at=row.get("started_at"),
        completed_at=row.get("completed_at"),
        url=_mcp_text(row.get("url")),
        target_entity=_mcp_text(row.get("target_entity")),
        language=_mcp_text(row.get("language") or "en"),
        country=_mcp_text(row.get("country") or "US"),
        requested_probe_count=_visibility_int(row.get("requested_probe_count")),
        queued_probe_count=_visibility_int(row.get("queued_probe_count")),
        running_probe_count=_visibility_int(row.get("running_probe_count")),
        succeeded_probe_count=_visibility_int(row.get("succeeded_probe_count")),
        errored_probe_count=_visibility_int(row.get("errored_probe_count")),
        cancelled_probe_count=_visibility_int(row.get("cancelled_probe_count")),
        estimated_credits=_visibility_credit_text(row.get("estimated_credits")),
        settled_credits=_visibility_credit_text(row.get("settled_credits")),
        summary=_visibility_summary_with_rollup(row),
    )


def _existing_visibility_response(row: Dict[str, Any]) -> VisibilityRunCreateResponse:
    """Replay response for an idempotency key that already created a run.

    Local mode never skips probes at creation (there is no credit balance), so
    the skipped count comes from the creation metadata and stays 0.
    """

    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return VisibilityRunCreateResponse(
        action_decision_id=str(row.get("action_decision_id") or ""),
        run_id=str(row.get("id")),
        status=str(row.get("status") or "queued"),
        estimated_credits=_credit_text(),
        reserved_credits=_credit_text(),
        probe_count=int(row.get("requested_probe_count") or 0),
        queued_probe_count=int(row.get("queued_probe_count") or 0),
        skipped_probe_count=int(metadata.get("skipped_probe_count") or 0),
        skipped_reason=None,
        prompt_count=int(metadata.get("prompt_count") or 0),
        platform_count=int(metadata.get("platform_count") or 0),
    )


def _prompt_response_payload(
    results: List[Dict[str, Any]],
    payload: Any,
    *,
    run: Dict[str, Any],
    test: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Select one result and shape the capped prompt-response payload.

    Results come from probe rows in the same order as the status view, so
    result_index means the same thing in both tools.
    """

    selected_index = payload.result_index
    if selected_index is None and payload.platform:
        platform = _mcp_text(payload.platform).strip().lower()
        platform_matches = [idx for idx, item in enumerate(results) if _mcp_text(item.get("platform")).strip().lower() == platform]
        prompt_index = max(0, int(payload.prompt_index or 0))
        if prompt_index < len(platform_matches):
            selected_index = platform_matches[prompt_index]
    if selected_index is None:
        selected_index = max(0, int(payload.prompt_index or 0))
    if selected_index is None or selected_index < 0 or selected_index >= len(results):
        raise PromptResultNotFound(
            f"Prompt result not found (results available: {len(results)}, "
            f"run status: {_mcp_text(run.get('status') or 'unknown')})"
        )

    item = results[selected_index]
    text_slice = _mcp_slice_text(
        item.get("response_text"),
        offset=max(0, int(payload.offset or 0)),
        max_chars=max(1, min(int(payload.max_chars or 12000), 25000)),
    )
    response: Dict[str, Any] = {}
    if test is not None:
        response["test"] = test
    response.update({
        "run": run,
        "result_index": selected_index,
        "platform": _mcp_text(item.get("platform") or "unknown"),
        "prompt": _mcp_text(item.get("prompt")),
        "mentioned": bool(item.get("mentioned") or _mcp_mention_types(item)),
        "mention_types": _mcp_mention_types(item),
        "body_mentions": _mcp_dict(item.get("body_mentions")),
        "citation_mentions": _mcp_dict(item.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(item.get("competitor_mentions")),
        **text_slice,
    })
    if item.get("model"):
        response["model"] = item.get("model")
    search_trace = normalize_search_trace(item.get("search_trace"))
    if payload.include_citations is not False:
        response["citations"] = _mcp_string_list(item.get("citations"))
    else:
        response["citation_count"] = len(_mcp_string_list(item.get("citations")))
        search_trace = without_source_lists(search_trace)
    # None means the answer has no recorded trace: it failed, or it was
    # stored before Sleepwalker recorded searches.
    response["search_trace"] = search_trace
    return response


# ---------------------------------------------------------------------------
# AI Visibility probe execution results
# ---------------------------------------------------------------------------


def _visibility_probe_latency_ms(*values: Any) -> Optional[int]:
    for value in values:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return int(round(seconds * 1000))
    return None


def _visibility_probe_execution_error(
    probe: Dict[str, Any],
    *,
    message: str,
    code: str = "probe_error",
) -> Dict[str, Any]:
    prompt = _mcp_text(probe.get("prompt"))
    platform = _mcp_text(probe.get("platform") or "unknown")
    return {
        "probe_id": probe.get("id"),
        "run_id": probe.get("run_id"),
        "user_id": probe.get("user_id"),
        "status": "errored",
        "result": {
            "user_id": probe.get("user_id"),
            "run_id": probe.get("run_id"),
            "probe_id": probe.get("id"),
            "platform": platform,
            "model": probe.get("model"),
            "prompt": prompt,
            "response_text": "",
            "response_excerpt": "",
            "citations": [],
            "body_mentions": {},
            "citation_mentions": {},
            "competitor_mentions": {},
            "mentioned": False,
            "tokens_used": 0,
            "latency_ms": None,
            "error_code": code,
            "error_message": message,
            "provider_metadata": {"source": "visibility_probe_worker"},
        },
    }


def _visibility_probe_execution_from_ac_result(
    probe: Dict[str, Any],
    ac_result: Any,
    *,
    platform: str,
    prompt: str,
) -> Dict[str, Any]:
    """Map one query_citations result for a single-prompt probe to a result row.

    This is the second half of the engine's _execute_visibility_probe, split
    out so the provider call can stay in the backend module.
    """

    ac_payload = ac_result if isinstance(ac_result, dict) else {}
    results = ac_payload.get("results") if isinstance(ac_payload.get("results"), list) else []
    first_result = results[0] if isinstance(results, list) and results else {}
    if not isinstance(first_result, dict) or not first_result:
        return _visibility_probe_execution_error(
            probe,
            code="provider_error",
            message=_mcp_text(ac_payload.get("error") or "No provider result returned"),
        )

    error_message = _mcp_text(first_result.get("error") or ac_payload.get("error"))
    errored = _is_errored_result(first_result)
    if errored and not error_message:
        error_message = "Empty provider response"

    response_text = _mcp_text(first_result.get("response_text"))
    latency_ms = _visibility_probe_latency_ms(
        first_result.get("elapsed_seconds"),
        ac_payload.get("elapsed_seconds"),
    )
    prompt_provider_metadata = _mcp_dict(first_result.get("provider_metadata"))
    provider_metadata = {
        "source": "visibility_probe_worker",
        "analysis_date": ac_payload.get("analysis_date"),
        "summary": _mcp_dict(ac_payload.get("summary")),
        "provider_platform": ac_payload.get("platform"),
        "total_tokens": ac_payload.get("total_tokens"),
        "elapsed_seconds": ac_payload.get("elapsed_seconds"),
    }
    if prompt_provider_metadata:
        provider_metadata["provider_response"] = prompt_provider_metadata
    search_trace = normalize_search_trace(first_result.get("search_trace"))
    if search_trace is not None:
        provider_metadata["search_trace"] = search_trace
    result_row = {
        "user_id": probe.get("user_id"),
        "run_id": probe.get("run_id"),
        "probe_id": probe.get("id"),
        "platform": _mcp_text(first_result.get("platform") or platform),
        "model": probe.get("model") or ac_payload.get("model"),
        "prompt": _mcp_text(first_result.get("prompt") or prompt),
        "response_text": response_text,
        "response_excerpt": _mcp_excerpt(response_text),
        "citations": _mcp_string_list(first_result.get("citations")),
        "body_mentions": _mcp_dict(first_result.get("body_mentions")),
        "citation_mentions": _mcp_dict(first_result.get("citation_mentions")),
        "competitor_mentions": _mcp_dict(first_result.get("competitor_mentions")),
        "mentioned": bool(first_result.get("mentioned")),
        "tokens_used": int(first_result.get("tokens_used") or 0),
        "latency_ms": latency_ms,
        "error_code": "provider_error" if errored else None,
        "error_message": error_message if errored else None,
        "provider_metadata": provider_metadata,
    }
    return {
        "probe_id": probe.get("id"),
        "run_id": probe.get("run_id"),
        "user_id": probe.get("user_id"),
        "status": "errored" if errored else "succeeded",
        "result": result_row,
    }


# ---------------------------------------------------------------------------
# Content Intelligence
# ---------------------------------------------------------------------------


def _content_run_credit_text(value: Any) -> str:
    return _credit_text(value)


def _content_run_create_response(row: Dict[str, Any]) -> ContentRunCreateResponse:
    return ContentRunCreateResponse(
        action_decision_id=str(row.get("action_decision_id") or ""),
        run_id=str(row.get("id")),
        status=str(row.get("status") or "queued"),
        estimated_credits=_content_run_credit_text(row.get("estimated_credits")),
        analysis_depth=str(row.get("analysis_depth") or CI_ANALYSIS_DEPTH_FULL),
    )


def _content_run_list_item(row: Dict[str, Any]) -> ContentRunListItem:
    return ContentRunListItem(
        run_id=_mcp_text(row.get("id")),
        status=_mcp_text(row.get("status") or "queued"),
        source=row.get("source"),
        created_at=row.get("created_at"),
        started_at=row.get("started_at"),
        completed_at=row.get("completed_at"),
        url=_mcp_text(row.get("url")),
        language=_mcp_text(row.get("language") or "en"),
        country=_mcp_text(row.get("country") or "US"),
        analysis_depth=_mcp_text(row.get("analysis_depth") or CI_ANALYSIS_DEPTH_FULL),
        overall_score=row.get("overall_score"),
        overall_band=row.get("overall_band"),
        estimated_credits=_content_run_credit_text(row.get("estimated_credits")),
        settled_credits=_content_run_credit_text(row.get("settled_credits")),
        explanation=row.get("explanation"),
    )


def _content_run_status_response(
    row: Dict[str, Any],
    *,
    include_result: bool = False,
) -> ContentRunStatusResponse:
    base = _response_model_dict(_content_run_list_item(row))
    return ContentRunStatusResponse(
        **base,
        action_decision_id=row.get("action_decision_id"),
        test_id=row.get("test_id"),
        ca_result=row.get("ca_result") if include_result and isinstance(row.get("ca_result"), dict) else None,
    )


def _format_ci_explanation(
    overall_band: str,
    overall_score: Optional[int],
    ca_result: Optional[Dict[str, Any]] = None,
    previous_score: Optional[int] = None,
) -> str:
    """Return a user-facing Content Intelligence explanation."""
    label = overall_band.replace("_", " ").title()
    if previous_score is not None and overall_score is not None:
        if overall_score > previous_score:
            base = f"Content Intelligence score improved to '{label}'."
        elif overall_score < previous_score:
            base = f"Content Intelligence score dropped to '{label}'."
        else:
            base = f"Content Intelligence score held at '{label}'."
    else:
        base = f"Content Intelligence score: '{label}'."

    if ca_result:
        scores = ca_result.get("scores", {})
        sufficiency = scores.get("sufficiency", {})
        reasoning = sufficiency.get("reasoning", "")
        if reasoning:
            first_sentence = reasoning.split(". ")[0].strip()
            if first_sentence and not first_sentence.endswith("."):
                first_sentence += "."
            return f"{base} {first_sentence}"

    return base


def _compact_trend_discovery_payload(trends_result: Dict[str, Any]) -> Dict[str, Any]:
    """Return trend discovery output without raw model or debug artifacts."""

    compact_trends = []
    for trend in (trends_result.get("trends") or [])[:5]:
        if not isinstance(trend, dict):
            continue
        compact_trends.append({
            "topic": _mcp_text(trend.get("topic")).strip(),
            "description": _mcp_text(trend.get("description")).strip(),
            "relevance": _mcp_text(trend.get("relevance")).strip(),
            "opportunity": _mcp_text(trend.get("opportunity")).strip(),
        })

    citations = [
        _mcp_text(citation).strip()
        for citation in (trends_result.get("citations") or [])
        if _mcp_text(citation).strip()
    ][:10]

    return {
        "industry": trends_result.get("industry"),
        "trends": compact_trends,
        "trend_count": len(compact_trends),
        "citations": citations,
        "citation_count": len(citations),
        "model": trends_result.get("model"),
        "tokens_used": trends_result.get("tokens_used"),
        "elapsed_seconds": trends_result.get("elapsed_seconds"),
        "analysis_date": trends_result.get("analysis_date"),
        "error": trends_result.get("error"),
    }


def _normalize_supplied_ci_trends(trends: Any) -> List[Dict[str, Any]]:
    """Normalize caller-supplied trend objects before passing them to scoring."""

    normalized: List[Dict[str, Any]] = []
    if not isinstance(trends, list):
        return normalized
    for trend in trends[:5]:
        if not isinstance(trend, dict):
            continue
        topic = _mcp_text(trend.get("topic")).strip()
        if not topic:
            continue
        normalized.append({
            "topic": topic,
            "description": _mcp_text(trend.get("description")).strip(),
            "relevance": _mcp_text(trend.get("relevance")).strip(),
            "opportunity": _mcp_text(trend.get("opportunity")).strip(),
        })
    return normalized


def _compact_content_score_payload(scores_result: Dict[str, Any]) -> Dict[str, Any]:
    """Return scoring output without raw model or debug artifacts."""

    trend_scores = []
    for item in (scores_result.get("trend_scores") or [])[:5]:
        if not isinstance(item, dict):
            continue
        trend_scores.append({
            "topic": _mcp_text(item.get("topic")).strip(),
            "topic_label": _mcp_text(item.get("topic_label")).strip(),
            "canonical_id": _mcp_text(item.get("canonical_id")).strip(),
            "relevance": item.get("relevance"),
            "coverage": item.get("coverage"),
            "gap": _mcp_text(item.get("gap")).strip(),
            "recommendation_label": _mcp_text(item.get("recommendation_label")).strip(),
            "recommendation": _mcp_text(item.get("recommendation")).strip(),
        })

    return {
        "page_type": scores_result.get("page_type"),
        "scope": scores_result.get("scope"),
        "sufficiency": scores_result.get("sufficiency") or {},
        "freshness": scores_result.get("freshness") or {},
        "trend_scores": trend_scores,
        "trend_score_count": len(trend_scores),
        "overall_score": scores_result.get("overall_score"),
        "overall_band": scores_result.get("overall_band"),
        "overall_score_note": scores_result.get("overall_score_note"),
        "top_recommendations": _mcp_string_list(scores_result.get("top_recommendations"))[:3],
        "top_recommendation_labels": _mcp_string_list(scores_result.get("top_recommendation_labels"))[:3],
        "model": scores_result.get("model"),
        "tokens_used": scores_result.get("tokens_used"),
        "elapsed_seconds": scores_result.get("elapsed_seconds"),
        "analysis_date": scores_result.get("analysis_date"),
        "error": scores_result.get("error"),
    }
