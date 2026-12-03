"""Local mode Content Intelligence with real provider calls.

Trend discovery makes one Perplexity call. Scoring without trends discovers
them first, so it uses Perplexity and OpenAI. The run uses the score depth,
the smaller of the two: one Perplexity and one OpenAI call.
"""

from __future__ import annotations

import pytest

from e2e_support.checks import assert_keys, assert_uuid, is_http_url
from e2e_support.local_mcp import CONTENT_TERMINAL
from e2e_support.prereq import require_keys

pytestmark = [pytest.mark.local, pytest.mark.providers, pytest.mark.anyio]

STATUS_TOOL = "get_sleepwalker_content_run_status"
CONTENT_BANDS = {"strong", "good", "average", "weak", "critical"}


def _check_trends(trends, where):
    assert isinstance(trends, list) and 1 <= len(trends) <= 5, f"{where}: {len(trends or [])} trends"
    for trend in trends:
        assert set(trend) == {"topic", "description", "relevance", "opportunity"}, f"{where}: {sorted(trend)}"
        assert trend["topic"].strip(), f"{where}: trend without a topic"


def _check_score(value, where):
    assert isinstance(value, (int, float)) and 0 <= value <= 100, f"{where}: {value!r}"


def _poll_check(data):
    if data.get("status") in {"queued", "running"}:
        action = data.get("next_action") or {}
        assert action.get("type") == "poll_status" and action.get("tool") == STATUS_TOOL, action


async def test_trends_score_and_a_content_run(local_server, e2e_settings):
    s = e2e_settings
    require_keys(s, "OPENAI_API_KEY", "PERPLEXITY_API_KEY")
    keys = {name: s.keys[name] for name in ("OPENAI_API_KEY", "PERPLEXITY_API_KEY")}

    async with local_server(keys=keys) as server:
        trends = (
            await server.call("discover_sleepwalker_content_trends", {"url": s.page_url}, timeout=240)
        )["trend_discovery"]
        score = (await server.call("score_sleepwalker_content", {"url": s.page_url}, timeout=420))["content_score"]

        created = await server.call(
            "create_sleepwalker_content_run", {"url": s.page_url, "analysis_depth": "score"}
        )
        run_id = assert_uuid(created["content_run"]["run_id"], "run_id")
        final = await server.poll(
            STATUS_TOOL, run_id, terminal=CONTENT_TERMINAL, timeout=s.run_timeout, on_poll=_poll_check
        )
        full = await server.call(STATUS_TOOL, {"run_id": run_id, "include_result": True})
        listed = await server.call("list_sleepwalker_content_runs", {})
        completed_only = await server.call("list_sleepwalker_content_runs", {"status": "completed"})
        failed_only = await server.call("list_sleepwalker_content_runs", {"status": "failed"})
        summaries = await server.call("get_sleepwalker_summaries", {"test_type": "content_intelligence"})
        no_answers = await server.call_error("get_sleepwalker_prompt_response", {"run_id": run_id})

    # Trend discovery.
    assert not trends.get("blocked") and not trends.get("site_error"), trends
    assert not trends.get("trend_discovery_issue"), trends.get("issue_message")
    assert trends["extraction_mode"] == "ssr" and trends["engine_mode"] == "ssr_only"
    assert trends["http_status"] == 200
    assert trends["language"] == "en" and trends["country"] == "US"
    assert isinstance(trends["industry"], str) and trends["industry"].strip()
    _check_trends(trends["trends"], "trend discovery")
    assert trends["trend_count"] == len(trends["trends"])
    assert len(trends["citations"]) == trends["citation_count"] <= 10
    assert all(is_http_url(citation) for citation in trends["citations"]), trends["citations"]
    assert trends["model"] and trends["error"] is None
    assert trends["payload_limits"]["content_view_returned"] is False

    # Scoring without trends: discovered trends, then scores and recommendations.
    assert not score.get("blocked") and not score.get("site_error"), score
    assert not score.get("content_score_issue"), score.get("issue_message")
    assert score["trend_source"] == "discovered"
    _check_trends(score["trends"], "content score")
    assert score["trend_count"] == len(score["trends"])
    assert_keys(
        score,
        ("page_type", "scope", "sufficiency", "freshness", "trend_scores", "trend_score_count", "overall_score",
         "overall_band", "top_recommendations", "model", "error"),
        "content score",
    )
    assert score["error"] is None and score["model"]
    _check_score(score["overall_score"], "overall_score")
    assert str(score["overall_band"]).lower() in CONTENT_BANDS, score["overall_band"]
    assert isinstance(score["sufficiency"], dict) and isinstance(score["freshness"], dict)
    assert len(score["trend_scores"]) == score["trend_score_count"] <= 5
    for item in score["trend_scores"]:
        assert item["topic"].strip()
    assert isinstance(score["top_recommendations"], list) and len(score["top_recommendations"]) <= 3

    # The run.
    run = created["content_run"]
    assert set(run) == {"action_decision_id", "run_id", "status", "estimated_credits", "analysis_depth"}
    assert run["status"] == "queued" and run["analysis_depth"] == "score" and run["estimated_credits"] == "0.00"
    assert created["next_action"]["type"] == "poll_status"
    assert created["next_action"]["tool"] == STATUS_TOOL
    assert created["next_action"]["arguments"] == {"run_id": run_id, "include_result": False}

    assert final["status"] == "completed", f"content run ended {final['status']}: {final.get('explanation')}"
    assert final["source"] == "mcp" and final["analysis_depth"] == "score"
    assert final["language"] == "en" and final["country"] == "US"
    assert final["created_at"] <= final["started_at"] <= final["completed_at"]
    assert final["test_id"] is None and final["ca_result"] is None
    assert final["estimated_credits"] == final["settled_credits"] == "0.00"
    _check_score(final["overall_score"], "run overall_score")
    assert str(final["overall_band"]).lower() in CONTENT_BANDS
    assert isinstance(final["explanation"], str) and final["explanation"].strip()
    assert final["next_action"]["type"] == "fetch_result"
    assert final["next_action"]["arguments"] == {"run_id": run_id, "include_result": True}

    result = full["ca_result"]
    assert "next_action" not in full
    assert result["analysis_depth"] == "score" and result["extraction_engine"] == "static"
    _check_trends(result["trends"]["trends"], "run trends")
    scores = result["scores"]
    assert scores["overall_score"] == final["overall_score"]
    assert scores["overall_band"] == final["overall_band"]
    assert "suggested_prompts" not in result, "a score run should not suggest prompts"

    assert [item["run_id"] for item in listed["runs"]] == [run_id]
    item = listed["runs"][0]
    assert item["status"] == "completed" and item["overall_score"] == final["overall_score"]
    assert listed["has_more"] is False and listed["next_starting_after"] is None
    assert [item["run_id"] for item in completed_only["runs"]] == [run_id]
    assert failed_only["runs"] == []

    rows = [row for row in summaries["summaries"] if row["run_id"] == run_id]
    assert len(rows) == 1, summaries
    row = rows[0]
    assert row["test_type"] == "content_intelligence" and row["test_type_label"] == "Content Intelligence"
    assert row["detail_tool"] == STATUS_TOOL and row["previous_run_id"] is None
    assert row["overall_score"] == final["overall_score"] and row["has_full_result"] is True

    assert "Content Intelligence run" in no_answers and STATUS_TOOL in no_answers
