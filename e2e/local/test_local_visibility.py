"""Local mode AI Visibility runs with real provider calls.

The main scenario sends one prompt to every selected platform (one probe each),
reads the answers, then makes a second, one-probe run on the same page and
brand to check the series, the comparison and the lookup by URL. The cancel
scenario costs one probe: a run on a single worker keeps the worker busy while
a second run is cancelled before any of its probes starts.
"""

from __future__ import annotations

import math
import uuid

import anyio
import pytest

from e2e_support.checks import (
    assert_keys,
    assert_uuid,
    check_visibility_result,
    check_visibility_summary,
    probe_problems,
    result_problems,
    url_variant,
)
from e2e_support.local_mcp import VISIBILITY_ACTIVE, VISIBILITY_TERMINAL
from e2e_support.prereq import require_cheapest_platform, require_platforms

pytestmark = [pytest.mark.local, pytest.mark.providers, pytest.mark.anyio]

STATUS_TOOL = "get_sleepwalker_visibility_run_status"
CREATE_TOOL = "create_sleepwalker_visibility_run"

CREATE_FIELDS = (
    "action_decision_id", "run_id", "status", "estimated_credits", "reserved_credits", "probe_count",
    "queued_probe_count", "skipped_probe_count", "skipped_reason", "prompt_count", "platform_count",
)
STATUS_FIELDS = (
    "run_id", "status", "source", "created_at", "started_at", "completed_at", "url", "target_entity",
    "language", "country", "requested_probe_count", "queued_probe_count", "running_probe_count",
    "succeeded_probe_count", "errored_probe_count", "cancelled_probe_count", "estimated_credits",
    "reserved_credits", "settled_credits", "summary", "ca_result", "probes",
)
CANCEL_FIELDS = {
    "run_id", "status", "already_terminal", "cancelled_now", "queued_probe_count", "running_probe_count",
    "succeeded_probe_count", "errored_probe_count", "cancelled_probe_count", "settled_credits",
    "released_credits", "billing_pending",
}


def _poll_check(data):
    """While a run is active, the status tool tells the agent to keep polling."""

    if data.get("status") in VISIBILITY_ACTIVE:
        action = data.get("next_action") or {}
        assert action.get("type") == "poll_status", action
        assert action.get("tool") == STATUS_TOOL


async def _run_to_completion(server, arguments, *, timeout):
    created = await server.call(CREATE_TOOL, arguments)
    run_id = assert_uuid(created["visibility_run"]["run_id"], "run_id")
    final = await server.poll(
        STATUS_TOOL, run_id, terminal=VISIBILITY_TERMINAL, timeout=timeout,
        arguments={"include_probes": True}, on_poll=_poll_check,
    )
    assert final["status"] == "completed", f"run {run_id} ended {final['status']}: {probe_problems(final['probes'])}"
    return created, final


async def test_visibility_runs_on_every_platform_then_series_and_reports(local_server, e2e_settings):
    s = e2e_settings
    platforms = list(require_platforms(s))
    cheapest = s.cheapest_platform
    count = len(platforms)
    first_args = {
        "url": s.page_url,
        "target_entity": s.brand,
        "prompts": [s.prompt],
        "platforms": platforms,
        "competitors": [s.competitor],
        "idempotency_key": f"e2e-{uuid.uuid4()}",
    }

    async with local_server() as server:
        # The create response returns at once with the run handle and the next step.
        created = await server.call(CREATE_TOOL, first_args)
        run = created["visibility_run"]
        assert_keys(run, CREATE_FIELDS, "create response")
        run_id = assert_uuid(run["run_id"], "run_id")
        assert run["status"] == "queued"
        assert run["probe_count"] == run["queued_probe_count"] == count
        assert run["prompt_count"] == 1 and run["platform_count"] == count
        assert run["skipped_probe_count"] == 0 and run["skipped_reason"] is None
        assert run["estimated_credits"] == run["reserved_credits"] == "0.00"
        action = created["next_action"]
        assert action["type"] == "poll_status" and action["tool"] == STATUS_TOOL
        assert action["arguments"]["run_id"] == run_id
        assert set(action["stop_when_status_in"]) == VISIBILITY_TERMINAL

        # The same idempotency key returns the same run and queues nothing new.
        replay = await server.call(CREATE_TOOL, first_args)
        assert replay["visibility_run"]["run_id"] == run_id

        final = await server.poll(
            STATUS_TOOL, run_id, terminal=VISIBILITY_TERMINAL, timeout=s.run_timeout,
            arguments={"include_probes": True}, on_poll=_poll_check,
        )
        assert final["status"] == "completed", f"run ended {final['status']}: {probe_problems(final['probes'])}"
        full = await server.call(STATUS_TOOL, {"run_id": run_id, "include_results": True})

        first_answer = await server.call("get_sleepwalker_prompt_response", {"run_id": run_id, "result_index": 0})
        last_platform = full["ca_result"]["results"][-1]["platform"]
        by_platform = await server.call(
            "get_sleepwalker_prompt_response", {"run_id": run_id, "platform": last_platform, "prompt_index": 0}
        )
        paged = await server.call(
            "get_sleepwalker_prompt_response",
            {"run_id": run_id, "result_index": 0, "max_chars": 40, "include_citations": False},
        )
        rest = await server.call(
            "get_sleepwalker_prompt_response", {"run_id": run_id, "result_index": 0, "offset": 40, "max_chars": 40}
        )
        out_of_range = await server.call_error("get_sleepwalker_prompt_response", {"run_id": run_id, "result_index": count})
        listed_once = await server.call("list_sleepwalker_visibility_runs", {})

        # A second, smaller run on the same page and brand: one probe.
        second_created, second_final = await _run_to_completion(
            server,
            {"url": s.page_url, "target_entity": s.brand, "prompts": [s.prompt], "platforms": [cheapest],
             "competitors": [s.competitor]},
            timeout=s.run_timeout,
        )
        second_id = second_final["run_id"]

        page_one = await server.call("list_sleepwalker_visibility_runs", {"limit": 1})
        page_two = await server.call(
            "list_sleepwalker_visibility_runs", {"limit": 1, "starting_after": page_one.get("next_starting_after")}
        )
        completed_only = await server.call("list_sleepwalker_visibility_runs", {"status": "completed"})
        summaries = await server.call("get_sleepwalker_summaries", {"days": 1})
        by_brand = await server.call("get_sleepwalker_summaries", {"brand_name": s.brand.upper()})
        content_only = await server.call("get_sleepwalker_summaries", {"test_type": "content_intelligence"})
        reports = await server.call("get_sleepwalker_reports_by_url", {"url": url_variant(s.page_url)})

    # The finished run: every probe succeeded on its platform.
    assert_keys(final, STATUS_FIELDS, "status response")
    assert final["source"] == "mcp"
    assert final["target_entity"] == s.brand
    assert final["language"] == "en" and final["country"] == "US"
    assert final["requested_probe_count"] == final["succeeded_probe_count"] == count
    assert final["queued_probe_count"] == final["running_probe_count"] == 0
    assert final["errored_probe_count"] == final["cancelled_probe_count"] == 0
    assert final["estimated_credits"] == final["reserved_credits"] == final["settled_credits"] == "0.00"
    assert final["created_at"] <= final["started_at"] <= final["completed_at"]
    assert final["next_action"]["type"] == "fetch_result"
    assert final["next_action"]["arguments"]["include_results"] is True
    assert final["ca_result"] is None
    probes = final["probes"]
    assert sorted(probe["platform"] for probe in probes) == sorted(platforms)
    for probe in probes:
        assert probe["status"] == "succeeded", probe_problems(probes)
        assert probe["attempt_count"] >= 1 and probe["started_at"] and probe["completed_at"]
        assert probe["prompt"] == s.prompt and probe["target_entity"] == s.brand
        # Like the engine, per-probe result excerpts come only with include_results.
        assert "result" not in probe

    # The full result: answers, citations and mention data per platform.
    assert "next_action" not in full, full.get("next_action")
    for probe in full["probes"]:
        excerpt = probe["result"]
        assert excerpt["response_excerpt"].strip(), probe["platform"]
        assert excerpt["citation_count"] >= 0 and excerpt["tokens_used"] >= 0
        assert isinstance(excerpt["mentioned"], bool)
    ca = full["ca_result"]
    results = ca["results"]
    assert len(results) == count, result_problems(results)
    for item in results:
        check_visibility_result(item, prompt=s.prompt, platforms=platforms)
    assert ca["results_total"] == ca["results_returned"] == count and ca["results_offset"] == 0
    assert set(ca["platform_results"]) == set(platforms)
    for platform, block in ca["platform_results"].items():
        assert [item["platform"] for item in block["results"]] == [platform]
        assert block["model"] == block["results"][0]["model"]
        check_visibility_summary(block["summary"], attempted=1, what=f"{platform} summary")
    assert ca["competitors"] == [s.competitor]
    assert ca["error"] is None
    summary = ca["summary"]
    check_visibility_summary(summary, attempted=count, what="run summary")
    mentioned = sum(1 for item in results if item["mentioned"])
    assert summary["mentioned_count"] == mentioned
    assert summary["mention_rate"] == math.ceil(mentioned * 100 / count)
    assert summary["overall_score"] == summary["mention_rate"]
    # The prompt names the brand's field; an answer that never names it points at mention detection.
    assert mentioned >= 1, "no platform mentioned the brand: " + "; ".join(
        f"{item['platform']}: {item['response_text'][:120]!r}" for item in results
    )
    assert summary.get("competitors_tracked") == [s.competitor]
    assert full["summary"]["overall_score"] == summary["overall_score"]

    # One answer at a time, in the same order as the status results.
    assert first_answer["run"]["id"] == run_id and first_answer["run"]["status"] == "completed"
    assert first_answer["result_index"] == 0
    assert first_answer["platform"] == results[0]["platform"]
    assert first_answer["prompt"] == s.prompt
    assert first_answer["model"] == results[0]["model"]
    assert first_answer["response_text"] == results[0]["response_text"][:12000]
    assert first_answer["citations"] == results[0]["citations"]
    assert first_answer["search_trace"] == results[0]["search_trace"]
    assert isinstance(first_answer["mention_types"], list)
    assert first_answer["mentioned"] is bool(results[0]["mentioned"] or first_answer["mention_types"])
    assert by_platform["platform"] == last_platform
    assert by_platform["response_text"] == results[-1]["response_text"][:12000]
    assert len(paged["response_text"]) <= 40
    assert "citations" not in paged and paged["citation_count"] == len(results[0]["citations"])
    # Without citation lists, the trace keeps its queries and counts but not its pages.
    slim_trace, full_trace = paged["search_trace"], results[0]["search_trace"]
    assert [search["queries"] for search in slim_trace["searches"]] == [search["queries"] for search in full_trace["searches"]]
    assert all(set(search) == {"queries"} for search in slim_trace["searches"]) and slim_trace["opened_pages"] == []
    assert slim_trace["source_count"] == full_trace["source_count"]
    if paged["response_text_chars"] > 40:
        assert paged["response_text_truncated"] is True and paged["next_offset"] == 40
        assert rest["response_text_offset"] == 40
        assert rest["response_text"] == results[0]["response_text"][40:80]
    assert "Prompt result not found" in out_of_range and f"results available: {count}" in out_of_range

    assert [item["run_id"] for item in listed_once["runs"]] == [run_id], "the idempotent replay created a run"
    item = listed_once["runs"][0]
    assert item["status"] == "completed" and item["succeeded_probe_count"] == count
    assert item["summary"]["overall_score"] == summary["overall_score"]

    # The second run.
    assert second_created["visibility_run"]["probe_count"] == 1
    assert second_final["requested_probe_count"] == second_final["succeeded_probe_count"] == 1

    # Pages of the run list, newest first.
    assert [item["run_id"] for item in page_one["runs"]] == [second_id]
    assert page_one["has_more"] is True and page_one["next_starting_after"] == second_id
    assert [item["run_id"] for item in page_two["runs"]] == [run_id]
    assert page_two["has_more"] is False and page_two["next_starting_after"] is None
    assert {item["run_id"] for item in completed_only["runs"]} == {run_id, second_id}

    # Summaries: both runs form one series, and the newer one is compared with the older.
    rows = {row["run_id"]: row for row in summaries["summaries"]}
    assert {run_id, second_id} <= set(rows)
    order = [row["run_id"] for row in summaries["summaries"]]
    assert order.index(second_id) < order.index(run_id), "summaries are not newest first"
    newer, older = rows[second_id], rows[run_id]
    for row in (newer, older):
        assert row["test_type"] == "ai_citations" and row["test_type_label"] == "AI Visibility"
        assert row["test_id"] is None and row["test_name"] is None
        assert row["brand_name"] == s.brand and row["competitors"] == [s.competitor]
        assert row["detail_tool"] == STATUS_TOOL
        assert row["has_full_result"] is True and row["status"] == "completed"
        assert isinstance(row["meaningful_change"], bool) and isinstance(row["meaningful_change_reasons"], list)
    assert older["previous_run_id"] is None and older["delta_mention_rate"] is None
    assert newer["previous_run_id"] == run_id
    assert set(older["platform_rates"]) == set(platforms)
    assert set(newer["platform_rates"]) == {cheapest}
    assert newer["delta_mention_rate"] == newer["mention_rate"] - older["mention_rate"]
    assert newer["platform_deltas"] == {
        cheapest: newer["platform_rates"][cheapest] - older["platform_rates"][cheapest]
    }
    assert {row["run_id"] for row in by_brand["summaries"]} >= {run_id, second_id}
    assert not {row["run_id"] for row in content_only["summaries"]} & {run_id, second_id}

    # The URL lookup finds the series under another spelling of the same address.
    assert reports["match_count"] == 1, reports
    match = reports["matches"][0]
    test = match["test"]
    assert test["id"] is None and test["name"] is None
    assert test["test_type"] == "ai_citations" and test["brand_name"] == s.brand
    assert test["match_type"] == "normalized_url" and test["status"] == "completed"
    assert [row["run_id"] for row in match["runs"]] == [second_id, run_id]
    assert match["runs"][0]["previous_run_id"] == run_id


async def test_cancel_stops_probes_that_have_not_started(local_server, e2e_settings):
    s = e2e_settings
    platform = require_cheapest_platform(s)
    base = {"url": s.page_url, "target_entity": s.brand, "platforms": [platform]}
    prompts = [
        "Name one popular programming language.",
        "Name one popular code editor.",
        "Name one popular web browser.",
    ]

    # One worker: the first run's probe keeps it busy, so the second run's
    # probes wait in the queue when the cancel arrives.
    async with local_server(extra_env={"SLEEPWALKER_MAX_WORKERS": "1"}) as server:
        blocker = (await server.call(CREATE_TOOL, {**base, "prompts": [s.prompt]}))["visibility_run"]
        target = (await server.call(CREATE_TOOL, {**base, "prompts": prompts}))["visibility_run"]
        cancelled = await server.call("cancel_sleepwalker_visibility_run", {"run_id": target["run_id"]})
        again = await server.call("cancel_sleepwalker_visibility_run", {"run_id": target["run_id"]})

        blocker_final = await server.poll(
            STATUS_TOOL, blocker["run_id"], terminal=VISIBILITY_TERMINAL, timeout=s.run_timeout,
            arguments={"include_probes": True},
        )
        # The worker is free now and has passed the cancelled probes.
        await anyio.sleep(2)
        target_final = await server.call(STATUS_TOOL, {"run_id": target["run_id"], "include_results": True})
        no_answer = await server.call_error("get_sleepwalker_prompt_response", {"run_id": target["run_id"]})
        finished_cancel = await server.call("cancel_sleepwalker_visibility_run", {"run_id": blocker["run_id"]})
        unknown = await server.call_error("cancel_sleepwalker_visibility_run", {"run_id": str(uuid.uuid4())})

    target_id = target["run_id"]
    assert target["probe_count"] == 3
    assert set(cancelled) == CANCEL_FIELDS, f"unexpected cancel response fields: {sorted(cancelled)}"
    assert cancelled == {
        "run_id": target_id,
        "status": "cancelled",
        "already_terminal": False,
        "cancelled_now": 3,
        "queued_probe_count": 0,
        "running_probe_count": 0,
        "succeeded_probe_count": 0,
        "errored_probe_count": 0,
        "cancelled_probe_count": 3,
        "settled_credits": "0.00",
        "released_credits": "0.00",
        "billing_pending": False,
    }, "the cancel arrived after a probe of the cancelled run had started"
    # Cancelling again changes nothing and says so.
    assert again["status"] == "cancelled" and again["already_terminal"] is True and again["cancelled_now"] == 0
    assert again["cancelled_probe_count"] == 3

    assert blocker_final["status"] == "completed", probe_problems(blocker_final["probes"])

    # None of the cancelled probes ran, even after the worker was free.
    assert target_final["status"] == "cancelled"
    assert target_final["cancelled_probe_count"] == target_final["requested_probe_count"] == 3
    assert target_final["succeeded_probe_count"] == target_final["errored_probe_count"] == 0
    assert target_final["started_at"] is None and target_final["completed_at"]
    for probe in target_final["probes"]:
        assert probe["status"] == "cancelled", probe
        assert probe["attempt_count"] == 0 and probe["started_at"] is None, probe
        assert "result" not in probe, probe
    assert target_final["ca_result"]["results_total"] == 0
    assert target_final["next_action"]["type"] == "explain_terminal_status"
    assert "results available: 0" in no_answer and "cancelled" in no_answer

    # Cancelling a finished run is a no-op that reports its state.
    assert finished_cancel["status"] == "completed" and finished_cancel["already_terminal"] is True
    assert finished_cancel["cancelled_now"] == 0 and finished_cancel["succeeded_probe_count"] == 1
    assert "not found" in unknown.lower()
