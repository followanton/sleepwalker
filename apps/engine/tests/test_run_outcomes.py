"""What a run says when questions fail, and how it is compared with the run before it."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import engine_service
import local_backend
import local_views
from tests.test_engine_service import _FakeDatabase, _as_user, _normalize_public_test_url

TEST_ID = "00000000-0000-4000-8000-000000000401"
USER_ID = "user-outcomes"
SAVED_TEST = {
    "id": TEST_ID, "user_id": USER_ID, "name": "Brand", "url": "https://example.com", "test_type": "ai_citations",
    "brand_name": "Example", "prompts": ["best tools"], "ai_platforms": "perplexity,openai", "competitors": ["Acme"],
}


def _answer(platform, mentioned, *, prompt="best tools"):
    return {
        "platform": platform, "prompt": prompt, "mentioned": mentioned, "error": None, "citations": [],
        "response_text": "Many people like it.",
    }


def _failure(platform, *, prompt="best tools", error="The provider did not answer"):
    return {"platform": platform, "prompt": prompt, "mentioned": False, "error": error, "citations": []}


def _run(name, *results, **fields):
    return {"id": name, "test_id": TEST_ID, "status": "completed", "ca_result": {"results": list(results)}, **fields}


@pytest.fixture(params=[engine_service, local_views], ids=["engine", "local mode"])
def views(request):
    return request.param


# Comparing runs -------------------------------------------------------------------


def test_a_run_without_answers_is_not_compared(views):
    good = _run("good", _answer("perplexity", True), _answer("openai", True))
    failed = _run("failed", _failure("perplexity"), _failure("openai"))

    after_a_failure = views._build_mcp_run_summary(good, SAVED_TEST, failed)
    assert after_a_failure["mention_rate"] == 100
    assert after_a_failure["delta_mention_rate"] is None and after_a_failure["platform_deltas"] == {}
    assert after_a_failure["meaningful_change"] is False

    the_failure = views._build_mcp_run_summary(failed, SAVED_TEST, good)
    assert the_failure["mention_rate"] is None and the_failure["visibility_metrics"]["mention_rate"] is None
    assert the_failure["delta_mention_rate"] is None and the_failure["platform_rates"] == {}
    assert the_failure["meaningful_change_reasons"] == ["high provider error count"]


def test_a_platform_that_only_failed_did_not_drop_to_zero(views):
    before = _run("before", _answer("perplexity", True), _answer("openai", True))
    now = _run("now", _answer("perplexity", True), _failure("openai"))

    summary = views._build_mcp_run_summary(now, SAVED_TEST, before)

    assert summary["platform_rates"] == {"perplexity": 100}
    assert summary["platform_deltas"] == {"perplexity": 0}
    assert summary["meaningful_change"] is False

    silent = _run("silent", _answer("perplexity", True), _answer("openai", False))
    assert "openai visibility dropped to 0" in views._build_mcp_run_summary(silent, SAVED_TEST, before)["meaningful_change_reasons"]


def test_a_content_run_without_a_score_is_not_compared(views):
    test = {**SAVED_TEST, "test_type": "content_intelligence"}
    trend = {"canonical_id": "new", "relevance": 90, "coverage": 10}
    good = {"id": "good", "status": "completed", "overall_score": 82, "overall_band": "good",
            "ca_result": {"scores": {"overall_score": 82}, "delta": {"new_meaningful_trends": [trend]}}}
    failed = {"id": "failed", "status": "site_error", "overall_score": None, "overall_band": "site_error", "ca_result": {}}
    before = {"id": "before", "status": "completed", "overall_score": 60, "overall_band": "average", "ca_result": {}}

    for previous in (None, failed):
        summary = views._build_mcp_run_summary(good, test, previous)
        assert (summary["delta_overall_score"], summary["band_changed"], summary["meaningful_change"]) == (None, False, False)
        # The new trends of a first run are still counted.
        assert summary["new_meaningful_trends_count"] == 1

    assert views._build_mcp_run_summary(good, test, before)["meaningful_change_reasons"] == [
        "overall score changed by +22 points", "overall band changed", "new meaningful trends detected",
    ]


def test_an_alert_compares_with_the_last_run_that_got_answers():
    runs = [
        _run("failed", _failure("perplexity")),
        _run("empty") | {"ca_result": {}},
        _run("good", _answer("perplexity", True), _answer("perplexity", False)),
        _run("older", _answer("perplexity", True)),
    ]
    query = Mock()
    for step in ("select", "eq", "is_null", "order", "limit"):
        getattr(query, step).return_value = query
    query.not_ = query
    query.execute.return_value = SimpleNamespace(data=[{"ca_result": run["ca_result"]} for run in runs])
    db = SimpleNamespace(table=lambda name: query)

    assert engine_service._fetch_previous_ac_mention_rate(db, TEST_ID) == 50.0
    query.execute.return_value = SimpleNamespace(data=[{"ca_result": runs[0]["ca_result"]}])
    assert engine_service._fetch_previous_ac_mention_rate(db, TEST_ID) is None


# Running a saved test ---------------------------------------------------------------


@pytest.fixture
def saved_run(monkeypatch):
    """Runs the saved test over HTTP with these provider results, and notes what happens to the credits."""

    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    _as_user(monkeypatch, USER_ID)
    credits = SimpleNamespace(settled=[], released=[])
    monkeypatch.setattr(engine_service, "_reserve_one_off_action_credits", lambda *a, **kw: {"estimated_credits": 4})
    monkeypatch.setattr(engine_service, "_settle_one_off_action_credits", lambda *a, **kw: credits.settled.append(kw) or {"status": "settled"})
    monkeypatch.setattr(engine_service, "_release_one_off_action_credits", lambda *a, **kw: credits.released.append(kw) or {"status": "released"})
    db = _FakeDatabase([dict(SAVED_TEST)])
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    client = TestClient(engine_service.app, headers={"Authorization": "Bearer any-token"})

    def run(*results, during=lambda: None):
        monkeypatch.setattr(engine_service, "query_citations", lambda **kw: during() or {"results": list(results), "error": None})
        return client.post(f"/v1/tests/{TEST_ID}/run")

    return SimpleNamespace(run=run, credits=credits, db=db, client=client)


def test_a_saved_run_in_which_every_question_failed_uses_no_credits(saved_run, monkeypatch):
    key = "pplx-" + "a1B2" * 12
    monkeypatch.setenv("PERPLEXITY_API_KEY", key)
    done = saved_run.run(_failure("perplexity", error=f"401 for key {key}\nTry again"), _failure("openai"))

    body = done.json()
    assert done.status_code == 200 and body["status"] == "fail"
    assert body["explanation"].startswith("No answer: all 2 question(s) failed. First error: 401 for key")
    assert key not in body["explanation"] and "\n" not in body["explanation"]
    assert body["overall_score"] is None and len(body["ca_result"]["results"]) == 2
    assert saved_run.credits.settled == [] and len(saved_run.credits.released) == 1


def test_a_saved_run_with_one_answer_is_completed(saved_run):
    body = saved_run.run(_answer("perplexity", True), _failure("openai")).json()

    assert (body["status"], body["overall_score"]) == ("completed", 100)
    assert len(saved_run.credits.settled) == 1 and saved_run.credits.released == []


def test_a_test_that_is_running_cannot_be_deleted(saved_run):
    answers = []

    def delete_meanwhile():
        # Another request arrives in another thread while the providers answer.
        request = threading.Thread(target=lambda: answers.append(saved_run.client.delete(f"/v1/tests/{TEST_ID}")))
        request.start()
        request.join(10)

    assert saved_run.run(_answer("perplexity", True), during=delete_meanwhile).json()["status"] == "completed"
    [refused] = answers
    assert refused.status_code == 409 and refused.json()["detail"]["reason"] == "test_running"
    assert engine_service._running_managed_tests == {}
    assert saved_run.client.delete(f"/v1/tests/{TEST_ID}").json() == {"deleted": True, "test_id": TEST_ID}


def test_a_run_counts_as_running_before_its_test_is_read(saved_run, monkeypatch):
    # Otherwise a deletion could slip in between, and the run would be stored for nothing.
    seen = []
    load = engine_service._load_saved_test

    def load_and_look(db, user_id, test_id, *args, **kwargs):
        seen.append(dict(engine_service._running_managed_tests))
        return load(db, user_id, test_id, *args, **kwargs)

    monkeypatch.setattr(engine_service, "_load_saved_test", load_and_look)
    assert saved_run.run(_answer("perplexity", True)).status_code == 200
    assert seen[0] == {(USER_ID, TEST_ID): 1}
    assert engine_service._running_managed_tests == {}


# Content runs -------------------------------------------------------------------------


@pytest.mark.parametrize("module", [engine_service, local_backend], ids=["engine", "local mode"])
def test_a_page_without_a_score_ends_as_failed_without_more_paid_calls(module, monkeypatch):
    monkeypatch.setattr(module, "serialize_for_content_analysis", lambda *a, **kw: "text")
    monkeypatch.setattr(module, "content_view_has_substance", lambda view: True)
    monkeypatch.setattr(module, "discover_trends", lambda *a, **kw: {"trends": []})
    monkeypatch.setattr(module, "score_content", lambda *a, **kw: {"overall_score": None, "error": "The answer was not JSON"})
    for paid in ("generate_ac_prompts", "analyze_prompt_satisfaction"):
        monkeypatch.setattr(module, paid, Mock(side_effect=AssertionError("a paid call")))

    outcome = module._run_ci_analysis_from_extraction(
        url="https://example.com", extraction={"http_status": 200}, prev_scores=None, prev_ca_result=None,
        language="en", country="US", analysis_depth="full", include_delta=False, log_context="test",
    )

    assert outcome["status"] == "fail" and outcome["overall_score"] is None
    assert outcome["explanation"] == "CI pipeline failed: The page got no score. The answer was not JSON"
    assert engine_service._content_run_result_is_billable(outcome["status"]) is False


# What a request may ask for -----------------------------------------------------------


@pytest.mark.parametrize("request_model", [
    engine_service.VisibilityRunCreateRequest, local_backend._VisibilityRunCreateBody,
], ids=["engine", "local mode"])
def test_an_unknown_market_is_refused_instead_of_replaced(request_model):
    def market(**fields):
        body = request_model(url="https://example.com", target_entity="Example", **fields)
        return body.language, body.country

    assert market() == ("en", "US")
    assert market(language="", country=" ") == ("en", "US")
    assert market(language="pt_BR", country="nl") == ("pt-br", "NL")
    assert market(language="Dutch", country="Netherlands") == ("nl", "NL")
    for wrong, message in (({"country": "USA"}, "two-letter country code"), ({"language": "Klingon"}, "language code")):
        with pytest.raises(ValueError, match=message):
            market(**wrong)


# Reading results ------------------------------------------------------------------------


def test_the_results_of_a_finished_run_can_be_read_in_pages():
    run = {"id": "run-1", "status": "completed", "target_entity": "Example", "url": "https://example.com"}
    probes = [{"id": f"probe-{n}", "ordinal": n, "prompt": f"question {n}", "platform": "openai"} for n in range(5)]
    rows = [
        {"probe_id": f"probe-{n}", "response_text": f"answer {n}", "mentioned": n == 0, "citations": []} for n in range(5)
    ]
    merged = engine_service._merge_visibility_result_probe_metadata(probes, rows)
    run["compatibility_ca_result"] = engine_service._build_visibility_ca_result(run, merged)

    def page(**paging):
        response = engine_service._visibility_run_status_response(
            dict(run), probes=probes, results=rows, include_results=True, **paging
        )
        return response.ca_result

    whole, middle = page(), page(results_offset=1, results_limit=2)
    assert [item["prompt"] for item in whole["results"]] == [f"question {n}" for n in range(5)]
    assert [item["prompt"] for item in middle["results"]] == ["question 1", "question 2"]
    assert (middle["results_total"], middle["results_offset"], middle["results_returned"]) == (5, 1, 2)
    # The numbers always describe the whole run.
    assert middle["summary"] == whole["summary"] and whole["summary"]["mention_rate"] == 20


def _internal_mcp_client(monkeypatch, db):
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    monkeypatch.setattr(engine_service, "_require_internal_mcp_auth", lambda request: None)
    return TestClient(engine_service.app)


def test_the_newest_run_alone_is_still_compared_with_the_one_before(monkeypatch):
    now = engine_service.datetime.now(engine_service.timezone.utc)
    days_ago = lambda days: (now - engine_service.timedelta(days=days)).isoformat()  # noqa: E731
    runs = [
        _run("now", _answer("openai", False), user_id=USER_ID, created_at=days_ago(1)),
        _run("before", _answer("openai", True), user_id=USER_ID, created_at=days_ago(40)),
    ]
    client = _internal_mcp_client(monkeypatch, _FakeDatabase([dict(SAVED_TEST)], runs=runs))

    for limit in (1, 5):
        body = client.post(f"/v1/internal/mcp/tests/{TEST_ID}/results", json={"user_id": USER_ID, "limit": limit}).json()
        # The older run is outside the 30 days, so it is only used for the comparison.
        assert [(run["run_id"], run["previous_run_id"], run["delta_mention_rate"]) for run in body["runs"]] == [("now", "before", -100)]


def test_a_scheduled_content_run_is_shown_as_the_score_it_was(monkeypatch):
    run_id = "00000000-0000-4000-8000-000000000402"
    test = {**SAVED_TEST, "test_type": "content_intelligence"}
    run = {
        "id": run_id, "test_id": TEST_ID, "user_id": USER_ID, "status": "completed", "url": test["url"],
        "created_at": "2026-12-20T00:00:00+00:00", "overall_score": 70, "overall_band": "good",
        "ca_result": {"scores": {"overall_score": 70}, "mcp": {"source": "scheduler", "billing": {}}},
    }
    db = _FakeDatabase([test], runs=[run])
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a, **kw: None)

    shown = engine_service._get_saved_content_run_status_for_user(db, user_id=USER_ID, run_id=run_id, include_result=True)
    assert (shown["source"], shown["analysis_depth"], shown["estimated_credits"]) == ("scheduler", "score", "3.00")

    whole = engine_service._get_saved_test_run_for_user(db, user_id=USER_ID, test_id=TEST_ID, run_id=run_id, request=None)
    assert whole["run"]["ca_result"] == {"scores": {"overall_score": 70}}


def test_no_prompts_are_written_from_an_error_page(monkeypatch):
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a, **kw: None)
    monkeypatch.setattr(engine_service, "_reserve_one_off_action_credits", lambda *a, **kw: None)
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: {"ssr": {"http_status": 503, "title": "Sorry"}})
    monkeypatch.setattr(engine_service, "generate_ac_prompts", Mock(side_effect=AssertionError("a paid call")))

    answer = engine_service._suggest_visibility_prompts_for_user(
        None, {"user_id": USER_ID}, engine_service.VisibilityPromptSuggestRequest(url="https://example.com", brand_name="Example"),
        None, audit_endpoint="test",
    )
    assert answer["site_error"] is True and answer["prompts"] == []
    assert "HTTP 503" in answer["site_error_message"] and answer["billing"]["billable"] is False
