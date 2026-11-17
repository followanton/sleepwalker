"""
Provider health computation.

Account-wide signal of "is this AI provider currently working?" derived from
the last 5 runs that included each platform (within a 24h window). Inputs may
come from legacy saved-run payloads or terminal infrastructure visibility
probes. Used by the frontend footer badges and the wizard inline warning.

Self-derived from prompt-level errors classified by `_is_errored_result`
(see ac_query.py). Account-wide aggregation: status is shared across all
users; provider uptime is not personal data.

Cold-start caveat: this signal updates after a user runs and gets errors,
so the first user to hit a freshly-broken provider gets no warning. An
active health-probe cron would solve that; passive aggregation is the
simpler v1.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from .ac_query import _is_errored_result


PLATFORMS = ("perplexity", "openai", "grok", "gemini")
RUNS_PER_PLATFORM = 5
WINDOW_HOURS = 24
TERMINAL_VISIBILITY_PROBE_STATUSES = frozenset({"succeeded", "errored", "timed_out"})

# Threshold constants. Minimum sample sizes prevent a single user's bad API key
# (or one flaky prompt) from flipping the global badge.
MIN_PROMPTS_FOR_VERDICT = 3
MIN_PROMPTS_FOR_DOWN = 5
UNSTABLE_RATE = 0.20
DOWN_RATE = 0.60


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    """Parse Supabase ISO-8601 timestamp to aware UTC datetime, or None."""
    if not ts:
        return None
    try:
        # Supabase returns e.g. "2026-04-30T12:34:56.789+00:00" or "...Z"
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _classify(error_rate: float, sample_size: int) -> str:
    """Map error rate + sample size to a status label."""
    if sample_size < MIN_PROMPTS_FOR_VERDICT:
        return "unknown"
    if error_rate >= DOWN_RATE and sample_size >= MIN_PROMPTS_FOR_DOWN:
        return "down"
    if error_rate >= UNSTABLE_RATE:
        return "unstable"
    return "operational"


def _empty_status() -> Dict[str, Any]:
    return {
        "status": "unknown",
        "error_rate": None,
        "sample_size": 0,
        "runs_considered": 0,
        "last_seen_at": None,
    }


def _runs_from_visibility_probes(
    probes: List[Dict[str, Any]],
    *,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Adapt terminal infrastructure probes to the legacy run input shape."""

    cutoff = now - timedelta(hours=WINDOW_HOURS)
    grouped: Dict[tuple[str, str], Dict[str, Any]] = {}

    for probe in probes or []:
        if not isinstance(probe, dict):
            continue
        run_id = str(probe.get("run_id") or "").strip()
        user_id = str(probe.get("user_id") or "").strip()
        platform = str(probe.get("platform") or "").strip().lower()
        status = str(probe.get("status") or "").strip().lower()
        completed_at = _parse_iso(probe.get("completed_at"))
        if (
            not run_id
            or platform not in PLATFORMS
            or status not in TERMINAL_VISIBILITY_PROBE_STATUSES
            or completed_at is None
            or completed_at < cutoff
        ):
            continue

        key = (user_id, run_id)
        grouped_run = grouped.setdefault(
            key,
            {
                "id": run_id,
                "user_id": user_id or None,
                "created_at": completed_at.isoformat(),
                "ca_result": {"results": []},
            },
        )
        existing_completed_at = _parse_iso(grouped_run.get("created_at"))
        if existing_completed_at is None or completed_at > existing_completed_at:
            grouped_run["created_at"] = completed_at.isoformat()

        result = {
            "platform": platform,
            "response_text": "completed" if status == "succeeded" else "",
        }
        if status != "succeeded":
            result["error"] = status
        grouped_run["ca_result"]["results"].append(result)

    return list(grouped.values())


def compute_provider_health(
    runs: List[Dict[str, Any]],
    *,
    visibility_probes: Optional[List[Dict[str, Any]]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Dict[str, Any]]:
    """Compute per-platform health from a list of recent runs.

    Args:
      runs: list of run records, each with at minimum `created_at` (ISO string)
            and `ca_result` (dict or None) containing a `results` list whose
            entries have a `platform` field. Ordering doesn't matter; this
            function sorts internally.
      visibility_probes: optional terminal infrastructure probe rows. They are
            grouped by run before applying the same last-five-runs rules.
      now:  current time (injected for tests). Defaults to UTC now.

    Returns: dict keyed by platform id with shape:
      { status, error_rate, sample_size, runs_considered, last_seen_at }

    "Last 5 runs involving platform X" semantics: for each platform
    independently, walk runs newest-first, collect up to RUNS_PER_PLATFORM
    runs that include that platform, then aggregate prompt-level errors
    across those runs only. A run that didn't query platform X contributes
    nothing to platform X's signal.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=WINDOW_HOURS)
    combined_runs = list(runs or [])
    combined_runs.extend(_runs_from_visibility_probes(visibility_probes or [], now=now))

    # Pre-sort runs newest-first; drop anything outside the window or shaped wrong.
    sortable: List[tuple[datetime, Dict[str, Any]]] = []
    for run in combined_runs:
        if not isinstance(run, dict):
            continue
        ts = _parse_iso(run.get("created_at"))
        if ts is None or ts < cutoff:
            continue
        sortable.append((ts, run))
    sortable.sort(key=lambda pair: pair[0], reverse=True)

    out: Dict[str, Dict[str, Any]] = {p: _empty_status() for p in PLATFORMS}

    for platform in PLATFORMS:
        runs_seen = 0
        prompts_total = 0
        prompts_errored = 0
        last_seen_at: Optional[datetime] = None

        for ts, run in sortable:
            ca_result = run.get("ca_result") or {}
            results = ca_result.get("results") if isinstance(ca_result, dict) else None
            if not isinstance(results, list):
                continue
            platform_prompts = [r for r in results if isinstance(r, dict) and r.get("platform") == platform]
            if not platform_prompts:
                continue

            runs_seen += 1
            if last_seen_at is None:
                last_seen_at = ts
            prompts_total += len(platform_prompts)
            prompts_errored += sum(1 for r in platform_prompts if _is_errored_result(r))

            if runs_seen >= RUNS_PER_PLATFORM:
                break

        if prompts_total == 0:
            continue  # leave _empty_status()
        error_rate = prompts_errored / prompts_total
        out[platform] = {
            "status": _classify(error_rate, prompts_total),
            "error_rate": round(error_rate, 4),
            "sample_size": prompts_total,
            "runs_considered": runs_seen,
            "last_seen_at": last_seen_at.isoformat() if last_seen_at else None,
        }

    return out
