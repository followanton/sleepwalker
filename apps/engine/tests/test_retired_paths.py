"""Retired features cannot fetch, bill, notify, or expose historical artifacts."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import engine_service as engine
import notifications
from tests.test_engine_service import _FakeDatabase, _as_user


OLD_TEST_ID = "00000000-0000-4000-8000-0000000000c1"


@pytest.mark.parametrize("path,method", [
    ("/v1/runs/sync", "post"),
    ("/v1/ci/run", "post"),
    ("/v1/runs/not-a-real-id/download", "get"),
    ("/v1/runs/Y3VzdG9tZXItYS9hcnRpZmFjdA/download", "get"),
    ("/v1/contact", "post"),
    ("/v1/public/contact", "post"),
    ("/v1/webhooks/resend", "post"),
    # The web console and its sign-in, removed in 0.2.0. API keys and MCP tokens
    # are managed on the server with manage.py.
    ("/v1/api/keys", "post"),
    ("/v1/api/keys", "get"),
    ("/v1/mcp/tokens", "post"),
    ("/v1/mcp/tokens", "get"),
    ("/v1/ac/generate-prompts", "post"),
    ("/api/provider_health", "get"),
])
def test_retired_routes_are_gone_and_never_execute(monkeypatch, path, method):
    no_work = Mock(side_effect=AssertionError("Retired route attempted work"))
    for name in ("process_url", "_build_run_dir", "get_database", "_normalize_url",
                 "_require_public_api_auth"):
        monkeypatch.setattr(engine, name, no_work)
    response = getattr(TestClient(engine.app), method)(path)
    assert response.status_code == 404
    no_work.assert_not_called()


@pytest.mark.parametrize("test_type", ["technical_monitoring", "unknown", None])
def test_retired_saved_tests_cannot_execute_or_notify(monkeypatch, test_type):
    test = {"id": OLD_TEST_ID, "user_id": "owner", "url": "http://127.0.0.1", "test_type": test_type}
    db = _FakeDatabase([test])
    monkeypatch.setattr(engine, "get_database", lambda: db)
    _as_user(monkeypatch, "owner")
    no_work = Mock(side_effect=AssertionError("Retired test attempted work"))
    for name in ("process_url", "_normalize_url", "_reserve_managed_run_credits"):
        monkeypatch.setattr(engine, name, no_work)
    response = TestClient(engine.app).post(f"/v1/tests/{OLD_TEST_ID}/run")
    assert response.status_code == 410
    assert engine._run_scheduled_test(db, test)["reason"] == "unsupported_test_type"
    assert db.run_inserts == []
    assert db.tests[OLD_TEST_ID] == test
    no_work.assert_not_called()


def test_retired_saved_test_requires_ownership(monkeypatch):
    db = _FakeDatabase(
        [{"id": OLD_TEST_ID, "user_id": "owner", "test_type": "technical_monitoring"}],
        profiles=[{"id": "other-user"}],
    )
    monkeypatch.setattr(engine, "get_database", lambda: db)
    _as_user(monkeypatch, "other-user")
    assert TestClient(engine.app).post(f"/v1/tests/{OLD_TEST_ID}/run").status_code == 404


@pytest.mark.parametrize("test_type", ["content_intelligence", "ai_citations"])
def test_notifications_are_email_only_and_preserve_preferences(monkeypatch, test_type):
    email = Mock(return_value=True)
    monkeypatch.setattr(notifications, "send_email_notification", email)
    monkeypatch.setattr(notifications.smtplib, "SMTP", Mock(side_effect=AssertionError("Unexpected SMTP")))
    profile = {"email": "user@example.test", "notify_email": True}
    test = {"id": "current", "test_type": test_type, "notify": True}
    assert notifications.notify_test_result(profile, test, "weak", "Score fell") == {"email_sent": True}
    email.assert_called_once()
    email.reset_mock()
    assert notifications.notify_test_result(profile, {**test, "notify": False}, "weak", "") == {"email_sent": False}
    assert notifications.notify_test_result({**profile, "notify_email": False}, test, "weak", "") == {"email_sent": False}
    assert notifications.notify_test_result(profile, {**test, "test_type": "technical_monitoring"}, "fail", "") == {"email_sent": False}
    email.assert_not_called()
    assert not hasattr(notifications, "send_slack_notification")


def test_suspension_lookup_failure_is_temporary_and_preserves_schedule(monkeypatch):
    db = Mock()
    db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.side_effect = RuntimeError("Unavailable")
    with pytest.raises(engine.HTTPException) as failure:
        engine._enforce_profile_not_suspended(db, "user")
    assert failure.value.status_code == 503
    result = engine._run_scheduled_test(db, {"id": "test", "user_id": "user", "url": "https://example.test", "test_type": "content_intelligence"})
    assert result["reason"] == "account_status_unavailable"
    db.table.return_value.update.assert_not_called()


@pytest.mark.parametrize("profile", [None, [], {}, {"id": "other"}])
def test_unverified_profile_cannot_run(profile):
    db = Mock()
    db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = profile
    with pytest.raises(engine.HTTPException) as failure:
        engine._enforce_profile_not_suspended(db, "user")
    assert failure.value.status_code == 503
