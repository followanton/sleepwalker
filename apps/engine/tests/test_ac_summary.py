"""
Unit tests for "honest mention rate" math in ac_query._build_summary.

Covers the rule that excludes errored prompts (provider 5xx, timeout)
from the mention-rate denominator across the backend, exports, and alerts.
A single transient Grok 503 must not look like a brand-visibility drop.

See also: engine_service._ac_drop_crossed_alert_threshold and the all-errored
current_rate=None handling in _execute_scheduled_ac_test.
"""

import pytest

from sleepwalker.ac_query import (
    _is_errored_result,
    _build_summary,
    _error_prompt_result,
)
import engine_service


def _ok(prompt: str = "p", mentioned: bool = True, text: str = "answer text") -> dict:
    """Build a minimal successful prompt result."""
    return {
        "prompt": prompt,
        "response_text": text,
        "citations": [],
        "body_mentions": {"brand_mentioned": mentioned, "url_mentioned": False, "domain_mentioned": False},
        "citation_mentions": {"brand_mentioned": False, "url_mentioned": False, "domain_mentioned": False},
        "mentioned": mentioned,
        "tokens_used": 10,
        "elapsed_seconds": 1.0,
    }


class TestIsErroredResult:
    def test_explicit_error_string(self):
        assert _is_errored_result(_error_prompt_result("p", "503 Service Unavailable")) is True

    def test_empty_response_text_is_errored(self):
        # Defensive: any path that yields empty text without setting `error` still counts.
        assert _is_errored_result(_ok(text="")) is True

    def test_whitespace_only_error_is_not_errored(self):
        # `_is_errored_result` strips the error string; whitespace-only must not flag.
        r = _ok()
        r["error"] = "   "
        assert _is_errored_result(r) is False

    def test_successful_result_is_not_errored(self):
        assert _is_errored_result(_ok()) is False

    def test_missing_fields_defaults_to_errored(self):
        # No response_text key at all → treated as errored (empty).
        assert _is_errored_result({"prompt": "p"}) is True

    def test_none_or_empty_is_not_errored(self):
        # Defensive guards: don't blow up on None or {} from upstream.
        assert _is_errored_result(None) is False
        assert _is_errored_result({}) is False


class TestBuildSummary:
    def test_all_successful_full_rate(self):
        s = _build_summary([_ok(mentioned=True), _ok(mentioned=True)])
        assert s["total_prompts"] == 2
        assert s["mentioned_count"] == 2
        assert s["mention_rate"] == 100
        assert s["errored_count"] == 0
        assert s["attempted_count"] == 2

    def test_all_errored_returns_zero_rate_with_counts(self):
        # Backend reports 0 here; engine_service is responsible for converting
        # this to None before alert comparisons (see test_alert_skips_when_all_errored).
        results = [_error_prompt_result("p1", "503"), _error_prompt_result("p2", "timeout")]
        s = _build_summary(results)
        assert s["total_prompts"] == 0
        assert s["mentioned_count"] == 0
        assert s["mention_rate"] == 0
        assert s["errored_count"] == 2
        assert s["attempted_count"] == 2

    def test_mixed_errored_excluded_from_denominator(self):
        # 1 mention out of 2 successful = 50%, not 1/5 = 20%.
        results = [
            _ok(mentioned=True),
            _ok(mentioned=False),
            _error_prompt_result("p3", "503"),
            _error_prompt_result("p4", "503"),
            _error_prompt_result("p5", "503"),
        ]
        s = _build_summary(results)
        assert s["total_prompts"] == 2
        assert s["mentioned_count"] == 1
        assert s["mention_rate"] == 50
        assert s["errored_count"] == 3
        assert s["attempted_count"] == 5

    def test_empty_results(self):
        s = _build_summary([])
        assert s["total_prompts"] == 0
        assert s["mentioned_count"] == 0
        assert s["mention_rate"] == 0
        assert s["errored_count"] == 0
        assert s["attempted_count"] == 0

    def test_rounding_uses_ceil_not_round(self):
        # 1 mention in 3 = 33.33% → ceil → 34, not a rounded 33.3.
        results = [_ok(mentioned=True), _ok(mentioned=False), _ok(mentioned=False)]
        s = _build_summary(results)
        assert s["mention_rate"] == 34

    def test_rounding_never_drops_single_mention_to_zero(self):
        # 1 in 200 = 0.5% → ceil → 1. Frontend product rule: a real mention
        # must never round to 0%.
        results = [_ok(mentioned=True)] + [_ok(mentioned=False) for _ in range(199)]
        s = _build_summary(results)
        assert s["mention_rate"] == 1

    def test_competitors_counted_only_on_successful_prompts(self):
        ok_with_comp = _ok(mentioned=False)
        ok_with_comp["competitor_mentions"] = {"in_body": ["Acme"], "in_citations": []}
        errored_with_phantom_comp = _error_prompt_result("p", "503")
        # Even if an errored result somehow had competitor data, it must not count.
        errored_with_phantom_comp["competitor_mentions"] = {"in_body": ["Acme"], "in_citations": []}

        s = _build_summary([ok_with_comp, errored_with_phantom_comp], competitors=["Acme"])
        assert s["competitor_stats"]["Acme"]["in_body"] == 1
        assert s["competitor_stats"]["Acme"]["total_mentions"] == 1


class TestAlertPlumbingForAllErrored:
    """The all-errored current_rate=None handling lives in engine_service, not
    _build_summary. These guard against false alerts for all-errored runs."""

    def test_alert_skips_when_current_rate_is_none(self):
        # Direct contract: None current_rate => no alert, regardless of previous.
        assert engine_service._ac_drop_crossed_alert_threshold(20, 100, None) is False
        assert engine_service._ac_drop_crossed_alert_threshold(50, 80, None) is False

    def test_derive_ac_mention_rate_returns_none_when_all_errored(self):
        # Ensures _fetch_previous_ac_mention_rate also returns None for an
        # all-errored historical run (so previous_rate is None too, and no alert fires).
        results = [_error_prompt_result("p1", "503"), _error_prompt_result("p2", "timeout")]
        assert engine_service._derive_ac_mention_rate(results) is None

    def test_derive_ac_mention_rate_matches_build_summary_for_mixed(self):
        # Backend re-derivation must agree with _build_summary for non-errored cases.
        results = [_ok(mentioned=True), _ok(mentioned=False), _error_prompt_result("p3", "503")]
        derived = engine_service._derive_ac_mention_rate(results)
        summary_rate = _build_summary(results)["mention_rate"]
        assert derived == summary_rate == 50


class TestAcRollup:
    @pytest.mark.parametrize(
        ("rate", "band"),
        [
            (100, "Strong"),
            (75, "Strong"),
            (74, "Good"),
            (50, "Good"),
            (49, "Average"),
            (25, "Average"),
            (24, "Weak"),
            (10, "Weak"),
            (9, "Critical"),
            (0, "Critical"),
        ],
    )
    def test_ac_band_thresholds(self, rate, band):
        assert engine_service._classify_ac_visibility_band(rate) == band

    def test_ac_rollup_uses_recomputed_results_over_stored_summary(self):
        ca_result = {
            "summary": {"mention_rate": 20, "total_prompts": 5, "errored_count": 0},
            "results": [_ok(mentioned=True), _ok(mentioned=False), _error_prompt_result("p3", "503")],
        }

        score, band = engine_service._derive_ac_rollup(ca_result)

        assert score == 50
        assert band == "Good"

    def test_ac_rollup_skips_all_errored_runs(self):
        ca_result = {
            "summary": {"mention_rate": 0, "total_prompts": 0, "errored_count": 2},
            "results": [_error_prompt_result("p1", "503"), _error_prompt_result("p2", "timeout")],
        }

        assert engine_service._derive_ac_rollup(ca_result) == (None, None)
