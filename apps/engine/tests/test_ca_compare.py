"""
Unit tests for sleepwalker.ca_compare: canonical_id-based sequential CI comparison.

Tests cover:
  - First-run (no previous data)
  - Score deltas and meaningful-change gating
  - Canonical ID set comparison for new meaningful trends
  - Relevance + coverage filtering
  - Hybrid meaningful_change (score or new meaningful trend)
  - Edge cases: empty dicts, missing keys, None values
"""

import sys, os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sleepwalker.ca_compare import (
    compare_ca_results,
    _safe_delta,
    _nested_score,
    _extract_canonical_ids,
    _extract_trend_score_list,
    SCORE_CHANGE_THRESHOLD,
    RELEVANCE_THRESHOLD,
    COVERAGE_CEILING,
)


# ---------------------------------------------------------------------------
# Helpers: build realistic ca_result fixtures
# ---------------------------------------------------------------------------

def _make_ca_result(
    overall_score=70,
    overall_band="moderate",
    sufficiency_score=65,
    freshness_score=60,
    trends=None,
):
    """Build a minimal but structurally valid ca_result dict.

    `trends` is a list of dicts with keys:
      canonical_id, topic, relevance, coverage
    """
    if trends is None:
        trends = []

    trend_scores_list = [
        {
            "canonical_id": t.get("canonical_id", ""),
            "topic": t.get("topic", ""),
            "relevance": t.get("relevance", 50),
            "coverage": t.get("coverage", 50),
            "gap": "",
            "recommendation": "",
        }
        for t in trends
    ]

    return {
        "scores": {
            "overall_score": overall_score,
            "overall_band": overall_band,
            "sufficiency": {"score": sufficiency_score, "verdict": "ok", "reasoning": ""},
            "freshness": {"score": freshness_score, "reasoning": ""},
            "trend_scores": trend_scores_list,
            "top_recommendations": [],
        },
    }


# ---------------------------------------------------------------------------
# Tests: first run
# ---------------------------------------------------------------------------

class TestFirstRun:
    def test_no_previous_returns_neutral_delta(self):
        curr = _make_ca_result()
        delta = compare_ca_results(None, curr)
        assert delta["meaningful_change"] is None
        assert delta["overall_score_delta"] is None
        assert delta["new_meaningful_trends"] == []

    def test_empty_dict_prev_returns_neutral_delta(self):
        """An empty dict is falsy, so it is treated as first run."""
        delta = compare_ca_results({}, _make_ca_result())
        assert delta["meaningful_change"] is None


# ---------------------------------------------------------------------------
# Tests: score deltas
# ---------------------------------------------------------------------------

class TestScoreDeltas:
    def test_no_change(self):
        prev = _make_ca_result(overall_score=70)
        curr = _make_ca_result(overall_score=70)
        delta = compare_ca_results(prev, curr)
        assert delta["overall_score_delta"] == 0
        assert delta["meaningful_change"] is False
        assert delta["new_meaningful_trends"] == []

    def test_small_change_not_meaningful(self):
        prev = _make_ca_result(overall_score=70)
        curr = _make_ca_result(overall_score=72)
        delta = compare_ca_results(prev, curr)
        assert delta["overall_score_delta"] == 2
        assert delta["meaningful_change"] is False

    def test_threshold_boundary_not_meaningful(self):
        """Delta exactly at threshold - 1 is not meaningful."""
        prev = _make_ca_result(overall_score=70)
        curr = _make_ca_result(overall_score=70 + SCORE_CHANGE_THRESHOLD - 1)
        delta = compare_ca_results(prev, curr)
        assert delta["meaningful_change"] is False

    def test_threshold_boundary_meaningful(self):
        """Delta exactly at threshold is meaningful."""
        prev = _make_ca_result(overall_score=70)
        curr = _make_ca_result(overall_score=70 + SCORE_CHANGE_THRESHOLD)
        delta = compare_ca_results(prev, curr)
        assert delta["meaningful_change"] is True

    def test_large_drop_meaningful(self):
        prev = _make_ca_result(overall_score=80)
        curr = _make_ca_result(overall_score=60)
        delta = compare_ca_results(prev, curr)
        assert delta["overall_score_delta"] == -20
        assert delta["meaningful_change"] is True

    def test_sufficiency_and_freshness_deltas(self):
        prev = _make_ca_result(sufficiency_score=50, freshness_score=40)
        curr = _make_ca_result(sufficiency_score=60, freshness_score=55)
        delta = compare_ca_results(prev, curr)
        assert delta["sufficiency_score_delta"] == 10
        assert delta["freshness_score_delta"] == 15



# ---------------------------------------------------------------------------
# Tests: canonical_id trend comparison
# ---------------------------------------------------------------------------

class TestCanonicalIdComparison:
    def test_same_canonical_ids_no_new_trends(self):
        """Same trends across runs → no new meaningful trends."""
        trends = [{"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 20}]
        prev = _make_ca_result(trends=trends)
        curr = _make_ca_result(trends=trends)
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []


    def test_new_canonical_id_low_relevance_not_meaningful(self):
        """New trend with low relevance → not meaningful (irrelevant to page)."""
        prev = _make_ca_result(trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
        ])
        curr = _make_ca_result(trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
            {"canonical_id": "blockchain-supply", "topic": "Blockchain supply chain", "relevance": 30, "coverage": 10},
        ])
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []

    def test_new_canonical_id_high_coverage_not_meaningful(self):
        """New trend with high coverage → not meaningful (page already covers it)."""
        prev = _make_ca_result(trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
        ])
        curr = _make_ca_result(trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
            {"canonical_id": "ai-schema-generators", "topic": "AI schema generators", "relevance": 75, "coverage": 60},
        ])
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []

    def test_meaningful_trend_makes_change_meaningful_without_score_shift(self):
        """New meaningful trend triggers meaningful_change even without score shift."""
        prev = _make_ca_result(overall_score=70, trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
        ])
        curr = _make_ca_result(overall_score=70, trends=[
            {"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50},
            {"canonical_id": "ai-schema-generators", "topic": "AI schema generators", "relevance": 75, "coverage": 10},
        ])
        delta = compare_ca_results(prev, curr)
        assert delta["overall_score_delta"] == 0
        assert delta["meaningful_change"] is True  # triggered by new meaningful trend
        assert len(delta["new_meaningful_trends"]) == 1
        assert delta["new_meaningful_trends"][0]["canonical_id"] == "ai-schema-generators"

    def test_score_shift_meaningful_without_new_trends(self):
        """Score shift alone triggers meaningful_change."""
        trends = [{"canonical_id": "ai-healthcare", "topic": "AI in healthcare", "relevance": 80, "coverage": 50}]
        prev = _make_ca_result(overall_score=60, trends=trends)
        curr = _make_ca_result(overall_score=70, trends=trends)
        delta = compare_ca_results(prev, curr)
        assert delta["meaningful_change"] is True
        assert delta["new_meaningful_trends"] == []

    def test_rephrased_trend_same_canonical_id_no_new(self):
        """Same canonical_id with different topic wording → not new."""
        prev = _make_ca_result(trends=[
            {"canonical_id": "ai-schema-generators", "topic": "AI-powered schema generators", "relevance": 80, "coverage": 20},
        ])
        curr = _make_ca_result(trends=[
            {"canonical_id": "ai-schema-generators", "topic": "Dynamic schema generation tools", "relevance": 80, "coverage": 20},
        ])
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []


# ---------------------------------------------------------------------------
# Tests: edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_missing_canonical_id_skipped(self):
        """Trends without canonical_id are ignored."""
        prev = _make_ca_result(trends=[])
        curr = _make_ca_result()
        # Manually inject a trend without canonical_id
        curr["scores"]["trend_scores"] = [{"topic": "AI", "coverage": 10, "relevance": 80}]
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []

    def test_missing_scores_in_curr(self):
        prev = _make_ca_result()
        curr = {"scores": {}}
        delta = compare_ca_results(prev, curr)
        assert delta["overall_score_delta"] is None
        assert delta["new_meaningful_trends"] == []

    def test_relevance_at_threshold_boundary(self):
        """Relevance exactly at threshold is included."""
        prev = _make_ca_result(trends=[])
        curr = _make_ca_result(trends=[
            {"canonical_id": "new-trend", "topic": "New trend", "relevance": RELEVANCE_THRESHOLD, "coverage": COVERAGE_CEILING},
        ])
        delta = compare_ca_results(prev, curr)
        assert len(delta["new_meaningful_trends"]) == 1

    def test_coverage_above_ceiling_excluded(self):
        """Coverage just above ceiling is excluded."""
        prev = _make_ca_result(trends=[])
        curr = _make_ca_result(trends=[
            {"canonical_id": "new-trend", "topic": "New trend", "relevance": 80, "coverage": COVERAGE_CEILING + 1},
        ])
        delta = compare_ca_results(prev, curr)
        assert delta["new_meaningful_trends"] == []


# ---------------------------------------------------------------------------
# Tests: private helpers
# ---------------------------------------------------------------------------

class TestHelpers:
    def test_safe_delta_both_present(self):
        assert _safe_delta(80, 70) == 10
        assert _safe_delta(60, 70) == -10

    def test_safe_delta_none(self):
        assert _safe_delta(None, 70) is None
        assert _safe_delta(70, None) is None
        assert _safe_delta(None, None) is None

    def test_safe_delta_non_numeric(self):
        assert _safe_delta("abc", 70) is None

    def test_nested_score_extracts_dict(self):
        scores = {"sufficiency": {"score": 65, "verdict": "ok"}}
        assert _nested_score(scores, "sufficiency") == 65

    def test_nested_score_missing_key(self):
        assert _nested_score({}, "sufficiency") is None

    def test_nested_score_not_dict(self):
        assert _nested_score({"sufficiency": 42}, "sufficiency") is None

    def test_extract_canonical_ids_empty(self):
        assert _extract_canonical_ids({}) == set()
        assert _extract_canonical_ids({"trend_scores": []}) == set()

    def test_extract_canonical_ids(self):
        scores = {"trend_scores": [
            {"canonical_id": "ai-healthcare", "topic": "AI", "coverage": 45, "relevance": 80},
            {"canonical_id": "cloud-native", "topic": "Cloud", "coverage": 30, "relevance": 60},
        ]}
        assert _extract_canonical_ids(scores) == {"ai-healthcare", "cloud-native"}

    def test_extract_canonical_ids_skips_empty(self):
        scores = {"trend_scores": [
            {"canonical_id": "", "topic": "AI", "coverage": 45, "relevance": 80},
            {"topic": "Cloud", "coverage": 30, "relevance": 60},
            "not_a_dict",
        ]}
        assert _extract_canonical_ids(scores) == set()

    def test_extract_trend_score_list(self):
        scores = {"trend_scores": [
            {"canonical_id": "ai-healthcare", "topic": "AI", "relevance": 80, "coverage": 45},
        ]}
        result = _extract_trend_score_list(scores)
        assert len(result) == 1
        assert result[0]["canonical_id"] == "ai-healthcare"
        assert result[0]["relevance"] == 80
        assert result[0]["coverage"] == 45

    def test_extract_trend_score_list_skips_bad_entries(self):
        scores = {"trend_scores": [
            {"canonical_id": "", "topic": "AI", "relevance": 80, "coverage": 45},
            "not_a_dict",
            {"canonical_id": "valid", "topic": "X", "relevance": "bad", "coverage": 30},
        ]}
        result = _extract_trend_score_list(scores)
        assert len(result) == 0



def test_cross_engine_comparison_resets_baseline():
    """Scores from different extraction engines must not produce deltas."""
    from sleepwalker.ca_compare import compare_ca_results

    prev = {"scores": {"overall_score": 95, "overall_band": "excellent"}}  # no engine stamp: counts as browser
    curr = {"extraction_engine": "static", "scores": {"overall_score": 60, "overall_band": "average"}}
    delta = compare_ca_results(prev, curr)
    assert delta["baseline_reset"] is True
    assert delta["baseline_reset_reason"] == "extraction_engine_changed"
    assert delta["previous_extraction_engine"] == "browser"
    assert delta["overall_score_delta"] is None, "cross-engine delta must not be reported"

    # Same engine on both sides: normal comparison, no reset.
    prev_static = {"extraction_engine": "static", "scores": {"overall_score": 70}}
    delta2 = compare_ca_results(prev_static, curr)
    assert "baseline_reset" not in delta2
    assert delta2["overall_score_delta"] == -10
