"""
Content Analysis · Sequential Comparison  (ca_compare.py)

Part of the Content Analysis pipeline (ca_* modules).
Does not affect core Sleepwalker SEO extraction; that pipeline is untouched.

Deterministic comparison of two consecutive ca_result snapshots.
Uses canonical_id (assigned by the scoring model) for trend identity matching,
and relevance + coverage to detect meaningful new opportunities.

Pipeline position:  Score → **Compare** (post-scoring, pre-response)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration: thresholds
# ---------------------------------------------------------------------------

# Minimum overall_score change to consider "meaningful"
SCORE_CHANGE_THRESHOLD = 5

# A trend is a "new meaningful opportunity" when relevance >= this and coverage <= COVERAGE_CEILING
RELEVANCE_THRESHOLD = 50  # moderately relevant trends qualify

# Coverage must be at or below this for a relevant trend to be flagged as opportunity
COVERAGE_CEILING = 45     # trends up to ~half coverage still qualify


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compare_ca_results(
    prev: Optional[Dict[str, Any]],
    curr: Dict[str, Any],
) -> Dict[str, Any]:
    """Compare two ca_result dicts and return a deterministic delta.

    Args:
        prev: The previous run's ca_result (may be None for first run).
        curr: The current run's ca_result.

    Returns:
        Dict with keys: meaningful_change, overall_score_delta,
        sufficiency_score_delta, freshness_score_delta,
        new_meaningful_trends.
    """
    if not prev:
        return _first_run_delta(curr.get("scores"))

    # Runs scored by different extraction engines are not comparable: scores
    # from a browser-rendered DOM versus static HTML differ for reasons the
    # page owner did not cause. A run without an extraction_engine stamp
    # counts as a browser run. Report a first-run delta with an explicit
    # baseline-reset marker instead of a cross-engine regression.
    curr_engine = curr.get("extraction_engine")
    prev_engine = prev.get("extraction_engine")
    if curr_engine and prev_engine != curr_engine:
        delta = _first_run_delta(curr.get("scores"))
        delta["baseline_reset"] = True
        delta["baseline_reset_reason"] = "extraction_engine_changed"
        delta["previous_extraction_engine"] = prev_engine or "browser"
        return delta

    prev_scores = prev.get("scores") or {}
    curr_scores = curr.get("scores") or {}

    # --- Score deltas ---
    overall_delta = _safe_delta(
        curr_scores.get("overall_score"),
        prev_scores.get("overall_score"),
    )
    suff_delta = _safe_delta(
        _nested_score(curr_scores, "sufficiency"),
        _nested_score(prev_scores, "sufficiency"),
    )
    fresh_delta = _safe_delta(
        _nested_score(curr_scores, "freshness"),
        _nested_score(prev_scores, "freshness"),
    )

    # --- Trend comparison via canonical_id ---
    prev_ids = _extract_canonical_ids(prev_scores)
    curr_trend_list = _extract_trend_score_list(curr_scores)

    new_meaningful: List[Dict[str, Any]] = [
        t for t in curr_trend_list
        if t["canonical_id"] not in prev_ids
        and t["relevance"] >= RELEVANCE_THRESHOLD
        and t["coverage"] <= COVERAGE_CEILING
    ]

    # --- Meaningful change: score shift or new meaningful trend ---
    score_shifted = (
        overall_delta is not None
        and abs(overall_delta) >= SCORE_CHANGE_THRESHOLD
    )
    meaningful = score_shifted or len(new_meaningful) > 0

    return {
        "meaningful_change": meaningful,
        "overall_score_delta": overall_delta,
        "sufficiency_score_delta": suff_delta,
        "freshness_score_delta": fresh_delta,
        "new_meaningful_trends": new_meaningful,
    }


def _first_run_delta(curr_scores: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return delta for first run, surfacing actionable opportunities.

    On first run, we have no previous data to compare, but we can still
    identify trends that are highly relevant yet poorly covered.
    """
    first_run_opportunities: List[Dict[str, Any]] = []

    if curr_scores:
        curr_trend_list = _extract_trend_score_list(curr_scores)
        first_run_opportunities = [
            t for t in curr_trend_list
            if t["relevance"] >= RELEVANCE_THRESHOLD
            and t["coverage"] <= COVERAGE_CEILING
        ]

    return {
        "meaningful_change": None,  # No comparison possible on first run
        "overall_score_delta": None,
        "sufficiency_score_delta": None,
        "freshness_score_delta": None,
        "new_meaningful_trends": first_run_opportunities,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _safe_delta(curr_val: Any, prev_val: Any) -> Optional[int]:
    """Return curr - prev if both are numeric, else None."""
    if curr_val is None or prev_val is None:
        return None
    try:
        return int(curr_val) - int(prev_val)
    except (TypeError, ValueError):
        return None


def _nested_score(scores: Dict[str, Any], key: str) -> Optional[int]:
    """Extract a numeric score from a nested dict like sufficiency.score."""
    block = scores.get(key)
    if isinstance(block, dict):
        return block.get("score")
    return None


def _extract_canonical_ids(scores: Dict[str, Any]) -> set:
    """Return set of canonical_id strings from scores.trend_scores."""
    ids = set()
    for ts in scores.get("trend_scores") or []:
        if isinstance(ts, dict):
            cid = ts.get("canonical_id")
            if cid:
                ids.add(cid)
    return ids


def _extract_trend_score_list(scores: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return normalised list of {canonical_id, topic, relevance, coverage}."""
    result = []
    for ts in scores.get("trend_scores") or []:
        if not isinstance(ts, dict):
            continue
        cid = ts.get("canonical_id", "")
        if not cid:
            continue
        try:
            relevance = int(ts.get("relevance", 0))
            coverage = int(ts.get("coverage", 0))
        except (TypeError, ValueError):
            continue
        result.append({
            "canonical_id": cid,
            "topic": ts.get("topic", ""),
            "relevance": relevance,
            "coverage": coverage,
        })
    return result

