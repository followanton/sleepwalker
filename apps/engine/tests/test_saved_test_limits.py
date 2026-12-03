"""Saved AI Visibility tests get the same action limits as runs created through the API.

Saved tests are rows that users write through the database API, so a test can
hold more prompts, platforms or competitors than the console allows. Both the
manual run route and the scheduler check the default action limits
(sleepwalker/actions.py) before any credit reservation or provider call.
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import engine_service
from sleepwalker.actions import DEFAULT_ACTION_LIMITS, validate_saved_visibility_test
from tests.test_engine_service import _FakeSupabaseClient, _normalize_public_test_url

TEST_ID = "00000000-0000-4000-8000-000000000301"


def _saved_test(**overrides):
    test = {
        "id": TEST_ID,
        "user_id": "user-limits",
        "url": "example.com",
        "test_type": "ai_citations",
        "brand_name": "Example",
        "prompts": ["best example tools"],
        "ai_platforms": "perplexity",
        "competitors": ["Acme"],
    }
    test.update(overrides)
    return test


OVER_LIMIT_CASES = [
    pytest.param({"prompts": [f"prompt {n}" for n in range(101)]}, "too_many_prompts", id="prompts"),
    pytest.param({"prompts": ["x" * 501]}, "prompt_too_long", id="prompt-length"),
    pytest.param({"competitors": [f"Rival {n}" for n in range(11)]}, "too_many_competitors", id="competitors"),
]


@pytest.mark.parametrize(
    "prompts,platforms,competitors,reason",
    [
        ([f"p{n}" for n in range(101)], ["perplexity"], [], "too_many_prompts"),
        (["p" * 501], ["perplexity"], [], "prompt_too_long"),
        (["p"], ["perplexity", "openai", "grok", "gemini", "extra"], [], "too_many_platforms"),
        (["p"], ["perplexity"], [f"c{n}" for n in range(11)], "too_many_competitors"),
    ],
)
def test_validate_saved_visibility_test_names_the_broken_limit(prompts, platforms, competitors, reason):
    with pytest.raises(ValueError, match=reason):
        validate_saved_visibility_test(prompts, platforms, competitors)


def test_validate_saved_visibility_test_counts_probes_without_dedup():
    limits = DEFAULT_ACTION_LIMITS.__class__(max_prompts=500, max_probes=400)
    # 101 identical prompts on 4 platforms run 404 provider calls.
    with pytest.raises(ValueError, match="too_many_probes"):
        validate_saved_visibility_test(["same"] * 101, ["perplexity", "openai", "grok", "gemini"], (), limits)


def test_validate_saved_visibility_test_accepts_the_maximum():
    validate_saved_visibility_test(
        [f"prompt {n} " + "x" * 480 for n in range(100)],
        ["perplexity", "openai", "grok", "gemini"],
        [f"Rival {n}" for n in range(10)],
    )
    # Whitespace runs count once, as in the API.
    validate_saved_visibility_test(["word " + " " * 600 + "word"], ["perplexity"])


@pytest.fixture
def manual_run(monkeypatch):
    """The manual run route for one stored test, with every expensive step replaced."""

    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-limits", "email": "limits@example.com",
    })
    executed = Mock(side_effect=AssertionError("a run over the limits must not reach a provider"))
    reserve = Mock(side_effect=AssertionError("a run over the limits must not reserve credits"))
    monkeypatch.setattr(engine_service, "_execute_ac_run", executed)
    monkeypatch.setattr(engine_service, "_reserve_one_off_action_credits", reserve)

    def run(**overrides):
        fake_db = _FakeSupabaseClient([_saved_test(**overrides)])
        monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
        response = TestClient(engine_service.app).post(
            f"/v1/tests/{TEST_ID}/run", headers={"Authorization": "Bearer any-token"},
        )
        return response, fake_db

    return SimpleNamespace(run=run, executed=executed, reserve=reserve)


@pytest.mark.parametrize("overrides,reason", OVER_LIMIT_CASES)
def test_manual_run_of_a_saved_test_over_the_limits_is_refused(manual_run, overrides, reason):
    response, fake_db = manual_run.run(**overrides)

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["reason"] == "saved_test_over_limits"
    assert detail["errors"] == [reason]
    assert "limit" in detail["message"]
    manual_run.executed.assert_not_called()
    manual_run.reserve.assert_not_called()
    assert fake_db.run_inserts == []
    # The refused run never took one of the user's active run slots.
    assert "user-limits" not in engine_service._active_managed_runs_by_user


def test_manual_run_message_names_the_counts(manual_run):
    response, _ = manual_run.run(prompts=[f"prompt {n}" for n in range(150)])

    assert response.json()["detail"]["message"].startswith(
        "This saved test has 150 prompts, more than the limit of 100 per run."
    )


def test_manual_run_within_the_limits_runs_the_cleaned_lists(monkeypatch, manual_run):
    calls = []
    monkeypatch.setattr(engine_service, "_reserve_one_off_action_credits", lambda *a, **kw: None)
    monkeypatch.setattr(engine_service, "_execute_ac_run", lambda **kwargs: calls.append(kwargs) or {
        "url": "https://example.com", "status": "completed", "explanation": "ok", "ca_result": {},
    })

    response, _ = manual_run.run(prompts=["  first  ", "", "second"], competitors=["Acme", "", None])

    assert response.status_code == 200
    assert calls[0]["prompts"] == ["first", "second"]
    assert calls[0]["competitors"] == ["Acme"]


def _scheduled_db(test):
    calls = []

    def rpc(name, params):
        calls.append((name, params))
        if name == "start_scheduled_test_claim":
            data = {"started": True}
        elif name == "complete_scheduled_test_claim":
            data = {"already_completed": False}
        else:
            raise AssertionError(f"unexpected call {name}")
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))

    return SimpleNamespace(rpc=rpc, calls=calls, test=test)


@pytest.mark.parametrize("overrides,reason", OVER_LIMIT_CASES)
def test_scheduler_records_a_failed_run_for_a_test_over_the_limits(monkeypatch, overrides, reason):
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "_enforce_profile_not_suspended", lambda *a, **kw: None)
    monkeypatch.setattr(engine_service, "_execute_ac_run",
                        Mock(side_effect=AssertionError("a test over the limits must not reach a provider")))
    monkeypatch.setattr(engine_service, "_reserve_managed_run_credits",
                        Mock(side_effect=AssertionError("a test over the limits must not reserve credits")))
    monkeypatch.setattr(engine_service, "_get_available_credit_units",
                        Mock(side_effect=AssertionError("no credit check is needed")))
    test = {**_saved_test(**overrides), "_schedule_claim": "claim-limits"}
    db = _scheduled_db(test)

    result = engine_service._run_scheduled_test(db, test)

    assert result == {"test_id": TEST_ID, "status": "fail", "reason": "saved_test_over_limits", "errors": [reason]}
    assert [name for name, _ in db.calls] == ["start_scheduled_test_claim", "complete_scheduled_test_claim"]
    start = db.calls[0][1]
    # The claim starts without a credit reservation.
    assert start == {"p_test_id": TEST_ID, "p_claim_token": "claim-limits"}
    completion = db.calls[1][1]
    assert completion["p_claim_token"] == "claim-limits"
    assert completion["p_settled_credits"] == 0
    assert completion["p_run"]["status"] == "fail"
    assert "limit" in completion["p_run"]["explanation"]
    assert completion["p_run"]["url"] == "https://example.com"


def test_scheduled_run_within_the_limits_runs_the_cleaned_lists(monkeypatch):
    monkeypatch.setattr(engine_service, "_fetch_previous_ac_mention_rate", lambda *a: None)
    calls = []
    monkeypatch.setattr(engine_service, "_execute_ac_run", lambda **kwargs: calls.append(kwargs) or {
        "url": "https://example.com", "status": "completed", "explanation": "ok", "ca_result": {},
    })
    test = {**_saved_test(prompts=["  first  ", "", "second"], competitors=["Acme", "", None]),
            "_schedule_claim": "claim-clean", "_schedule_billing": None}
    db = _scheduled_db(test)

    engine_service._run_scheduled_ac_test(
        db, test, test_id=TEST_ID, user_id="user-limits", url="https://example.com", now_iso="2026-01-01T00:00:00+00:00",
    )

    assert calls[0]["prompts"] == ["first", "second"]
    assert calls[0]["competitors"] == ["Acme"]
