"""Tests for sleepwalker.provider_health.

Covers threshold boundaries, multi-platform runs, empty inputs, the
"last 5 runs involving X" semantics, and the 24h window.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sleepwalker.provider_health import (
    PLATFORMS,
    RUNS_PER_PLATFORM,
    compute_provider_health,
)


NOW = datetime(2026, 4, 30, 12, 0, 0, tzinfo=timezone.utc)


def _run(minutes_ago: int, results):
    """Helper: build a run record N minutes before NOW."""
    return {
        "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
        "ca_result": {"results": results},
    }


def _ok(platform: str):
    return {"platform": platform, "response_text": "Acme is great", "mentioned": True}


def _err(platform: str):
    return {"platform": platform, "error": "503 Service Unavailable", "response_text": ""}


def _probe(minutes_ago: int, run_id: str, platform: str, status: str = "succeeded"):
    return {
        "run_id": run_id,
        "user_id": "user-1",
        "platform": platform,
        "status": status,
        "completed_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
    }


# --- Empty / shape edge cases ---

def test_empty_runs_returns_unknown_for_all():
    out = compute_provider_health([], now=NOW)
    assert set(out.keys()) == set(PLATFORMS)
    for p in PLATFORMS:
        assert out[p]["status"] == "unknown"
        assert out[p]["error_rate"] is None
        assert out[p]["sample_size"] == 0
        assert out[p]["last_seen_at"] is None


def test_runs_outside_24h_window_ignored():
    runs = [_run(60 * 25, [_ok("perplexity")] * 10)]  # 25h ago
    out = compute_provider_health(runs, now=NOW)
    assert out["perplexity"]["status"] == "unknown"
    assert out["perplexity"]["sample_size"] == 0


def test_malformed_runs_dropped_silently():
    runs = [
        None,
        "not a dict",
        {"created_at": None, "ca_result": {"results": [_ok("openai")]}},
        {"created_at": NOW.isoformat(), "ca_result": None},
        {"created_at": NOW.isoformat(), "ca_result": {"results": "not a list"}},
        _run(5, [_ok("openai")] * 5),  # this one valid
    ]
    out = compute_provider_health(runs, now=NOW)
    assert out["openai"]["sample_size"] == 5
    assert out["openai"]["status"] == "operational"


def test_visibility_probes_are_grouped_into_runs_before_health_calculation():
    probes = [
        _probe(5, "infra-run-1", "gemini"),
        _probe(5, "infra-run-1", "gemini"),
        _probe(5, "infra-run-1", "gemini"),
    ]

    out = compute_provider_health([], visibility_probes=probes, now=NOW)

    assert out["gemini"]["status"] == "operational"
    assert out["gemini"]["runs_considered"] == 1
    assert out["gemini"]["sample_size"] == 3


def test_visibility_probe_errors_and_nonterminal_rows_are_classified_safely():
    probes = [
        _probe(5, "infra-run-1", "grok"),
        _probe(5, "infra-run-1", "grok"),
        _probe(5, "infra-run-1", "grok", "errored"),
        _probe(5, "infra-run-1", "grok", "running"),
        _probe(5, "infra-run-1", "grok", "cancelled"),
    ]

    out = compute_provider_health([], visibility_probes=probes, now=NOW)

    assert out["grok"]["status"] == "unstable"
    assert out["grok"]["sample_size"] == 3
    assert out["grok"]["error_rate"] == 0.3333


def test_visibility_probes_outside_window_or_without_identity_are_ignored():
    probes = [
        _probe(60 * 25, "old-run", "gemini"),
        {**_probe(5, "", "gemini"), "run_id": None},
        {**_probe(5, "unknown-platform", "gemini"), "platform": "unknown"},
    ]

    out = compute_provider_health([], visibility_probes=probes, now=NOW)

    assert out["gemini"]["status"] == "unknown"
    assert out["gemini"]["sample_size"] == 0


# --- Threshold boundaries ---

def test_below_min_prompts_returns_unknown():
    # 2 prompts both errored: sample too small for verdict.
    runs = [_run(5, [_err("grok"), _err("grok")])]
    out = compute_provider_health(runs, now=NOW)
    assert out["grok"]["status"] == "unknown"
    assert out["grok"]["sample_size"] == 2


def test_operational_when_low_error_rate():
    # 10 prompts, 1 errored → 10% error rate → operational
    results = [_ok("openai")] * 9 + [_err("openai")]
    out = compute_provider_health([_run(5, results)], now=NOW)
    assert out["openai"]["status"] == "operational"
    assert out["openai"]["error_rate"] == 0.1


def test_unstable_at_20_percent_boundary():
    # Exactly 20% error rate → unstable (>= UNSTABLE_RATE)
    results = [_ok("perplexity")] * 8 + [_err("perplexity"), _err("perplexity")]
    out = compute_provider_health([_run(5, results)], now=NOW)
    assert out["perplexity"]["status"] == "unstable"
    assert out["perplexity"]["error_rate"] == 0.2


def test_down_requires_min_5_prompts_at_60_pct():
    # 4 prompts, 3 errored = 75% but only 4 samples → unstable, not down
    results = [_err("grok")] * 3 + [_ok("grok")]
    out = compute_provider_health([_run(5, results)], now=NOW)
    assert out["grok"]["status"] == "unstable"
    # Exactly five samples and 60% errors reaches the down boundary.
    results2 = [_err("grok")] * 3 + [_ok("grok")] * 2
    out2 = compute_provider_health([_run(5, results2)], now=NOW)
    assert out2["grok"]["status"] == "down"
    assert out2["grok"]["error_rate"] == 0.6


# --- Per-platform "last 5 runs involving X" semantics ---

def test_last_five_runs_per_platform_independent():
    # 7 runs: perplexity in all, openai in only the oldest 2.
    # Perplexity should consider its last 5; openai its only 2.
    runs = [_run(i * 5, [_ok("perplexity")] * 3) for i in range(5)]
    runs += [_run(60 + i * 5, [_ok("perplexity"), _err("openai")] * 2) for i in range(2)]
    out = compute_provider_health(runs, now=NOW)
    assert out["perplexity"]["runs_considered"] == RUNS_PER_PLATFORM
    assert out["perplexity"]["sample_size"] == 15  # 5 runs * 3 prompts
    assert out["openai"]["runs_considered"] == 2
    assert out["openai"]["sample_size"] == 4
    assert out["openai"]["status"] == "unstable"  # 100% errored, 4 samples


def test_run_with_no_target_platform_skipped_for_target():
    # Only openai in this run, so perplexity stays unknown
    out = compute_provider_health([_run(5, [_ok("openai")] * 5)], now=NOW)
    assert out["perplexity"]["status"] == "unknown"
    assert out["openai"]["status"] == "operational"


def test_last_seen_at_uses_newest_run_for_platform():
    runs = [
        _run(60, [_ok("gemini")] * 5),
        _run(5, [_ok("gemini")] * 5),
        _run(30, [_ok("gemini")] * 5),
    ]
    out = compute_provider_health(runs, now=NOW)
    expected = (NOW - timedelta(minutes=5)).isoformat()
    assert out["gemini"]["last_seen_at"] == expected


def test_aggregates_across_runs_in_window():
    # 5 runs each with 2 errored / 3 ok grok prompts → 10/25 = 40% → unstable
    runs = [_run(i * 5, [_err("grok")] * 2 + [_ok("grok")] * 3) for i in range(5)]
    out = compute_provider_health(runs, now=NOW)
    assert out["grok"]["sample_size"] == 25
    assert out["grok"]["error_rate"] == 0.4
    assert out["grok"]["status"] == "unstable"
