"""Credit enforcement is on by default.

These tests use the engine's code defaults (conftest clears every ENABLE_*
variable) and never set the enforcement switches. Before the defaults changed,
one-off actions, direct Content Intelligence runs and manual saved test runs
ran without any balance check, and scheduled runs only needed a balance above 0.
"""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import engine_service
from tests.test_engine_service import _VisibilityFakeClient, _normalize_public_test_url

SAVED_TEST_ID = "00000000-0000-4000-8000-000000000401"
INTERNAL_HEADERS = {"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET}


def _client_with_balance(monkeypatch, remaining, **tables):
    fake_db = _VisibilityFakeClient(
        credit_grants=[{"id": "grant-a", "user_id": "user-1", "remaining_credit_units": remaining}],
        **tables,
    )
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    return fake_db


def test_one_off_action_reserves_and_settles_by_default(monkeypatch):
    fake_db = _client_with_balance(monkeypatch, "10.00")
    monkeypatch.setattr(engine_service, "process_url",
                        lambda *a, **kw: {"ssr": {"http_status": 200, "body_text": "Useful page content"}})
    monkeypatch.setattr(engine_service, "serialize_for_content_analysis",
                        lambda extraction, url: "This is enough serialized content to settle the action.")

    resp = TestClient(engine_service.app).post(
        "/v1/internal/mcp/pages/content/serialize",
        headers=INTERNAL_HEADERS,
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 200
    billing = resp.json()["serialization"]["billing"]
    assert billing["credits_enforced"] is True
    assert billing["status"] == "settled"
    assert billing["settled_credits"] == "1.00"
    assert fake_db.tables["credit_grants"][0]["remaining_credit_units"] == "9.00"
    assert fake_db.tables["usage_events"][0]["status"] == "settled"


def test_one_off_action_without_balance_is_refused_before_any_fetch_by_default(monkeypatch):
    fake_db = _client_with_balance(monkeypatch, "0.00")
    fetch = Mock(side_effect=AssertionError("no page fetch without credits"))
    monkeypatch.setattr(engine_service, "process_url", fetch)

    resp = TestClient(engine_service.app).post(
        "/v1/internal/mcp/pages/content/serialize",
        headers=INTERNAL_HEADERS,
        json={"user_id": "user-1", "token_id": "tok-1", "url": "example.com"},
    )

    assert resp.status_code == 402
    assert resp.json()["detail"]["error"] == "insufficient_credits"
    fetch.assert_not_called()
    assert fake_db.tables["usage_events"] == []


def test_direct_content_run_reserves_and_refuses_without_balance_by_default(monkeypatch):
    user = {"user_id": "user-1", "email": "user@example.com"}
    monkeypatch.setattr(engine_service, "_require_public_api_auth", lambda request, **kw: dict(user))
    fake_db = _client_with_balance(monkeypatch, "2.00")
    client = TestClient(engine_service.app)

    refused = client.post("/v1/content-intelligence/runs", headers={"Authorization": "Bearer t"},
                          json={"url": "example.com", "analysis_depth": "score"})

    assert refused.status_code == 402
    assert refused.json()["detail"]["required_credits"] == 3.0
    assert fake_db.tables["content_runs"] == []


def test_manual_saved_run_without_balance_is_refused_by_default(monkeypatch):
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": "user-1", "email": "user@example.com",
    })
    provider = Mock(side_effect=AssertionError("no provider call without credits"))
    monkeypatch.setattr(engine_service, "_execute_ac_run", provider)
    fake_db = _client_with_balance(monkeypatch, "0.00", tests=[{
        "id": SAVED_TEST_ID, "user_id": "user-1", "url": "example.com", "test_type": "ai_citations",
        "brand_name": "Example", "prompts": ["best example tools"], "ai_platforms": "perplexity",
    }])

    resp = TestClient(engine_service.app).post(
        f"/v1/tests/{SAVED_TEST_ID}/run", headers={"Authorization": "Bearer any-token"},
    )

    assert resp.status_code == 402
    assert resp.json()["detail"]["error"] == "insufficient_credits"
    provider.assert_not_called()
    assert fake_db.tables["runs"] == []


def test_scheduled_run_needs_its_whole_price_by_default(monkeypatch):
    """A balance above 0 is no longer enough: the run's estimate must be covered."""

    provider = Mock(side_effect=AssertionError("no provider call without the whole price"))
    monkeypatch.setattr(engine_service, "_execute_ac_run", provider)
    fake_db = _client_with_balance(monkeypatch, "1.00", tests=[{
        "id": "scheduled-default", "_schedule_claim": "claim-default", "user_id": "user-1",
        "url": "example.com", "test_type": "ai_citations", "brand_name": "Example",
        "prompts": ["first prompt", "second prompt"], "ai_platforms": "perplexity", "schedule": "daily",
    }])

    result = engine_service._run_scheduled_test(fake_db, fake_db.tables["tests"][0])

    assert result["status"] == "skipped"
    assert result["reason"] == "insufficient_credits"
    assert result["required_credits"] == 2.0
    provider.assert_not_called()
    assert fake_db.tables["runs"] == []


@pytest.mark.parametrize("value,expected", [("false", False), ("0", False), ("off", False), ("", True), ("true", True)])
def test_the_switches_read_off_values_and_keep_the_default_when_blank(monkeypatch, value, expected):
    monkeypatch.setenv("ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", value)
    assert engine_service._env_flag("ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", True) is expected


def test_the_usage_note_describes_the_instance_settings(monkeypatch):
    assert engine_service._credit_enforcement_note() == (
        "Credits meter usage, and work the balance cannot cover is refused."
    )
    monkeypatch.setattr(engine_service, "ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT", False)
    assert "some other actions" in engine_service._credit_enforcement_note()
    monkeypatch.setattr(engine_service, "ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT", False)
    assert engine_service._credit_enforcement_note().startswith(
        "Credits meter usage. Only AI Visibility runs are refused for a low balance"
    )
