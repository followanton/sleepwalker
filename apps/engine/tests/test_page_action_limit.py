"""One user can have only a few page-fetching actions in progress at a time.

API keys have an hourly rate limit, but console sessions had none, so one
account could keep many slow page fetches open at once. The limit applies to
every caller of serialization, prompt suggestions, trend discovery and content
scoring: console sessions, API keys and the MCP server.
"""

import threading

import pytest
from fastapi.testclient import TestClient

import engine_service
from tests.test_engine_service import _FakeSupabaseClient, _normalize_public_test_url

USER = "user-pages"


@pytest.fixture
def busy_user(monkeypatch):
    """USER already has every page action slot in use, and no fetch may start."""

    monkeypatch.setattr(engine_service, "_MAX_ACTIVE_PAGE_ACTIONS_PER_USER", 2)
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    monkeypatch.setattr(engine_service, "process_url", lambda *a, **kw: pytest.fail("no fetch while every slot is busy"))
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: _FakeSupabaseClient([], profiles=[{
        "id": USER, "email": "pages@example.com", "suspended_at": None, "suspended_reason": None,
    }]))
    engine_service._active_page_actions_by_user[USER] = 2
    yield
    engine_service._active_page_actions_by_user.pop(USER, None)


def _assert_busy(response):
    assert response.status_code == 429
    detail = response.json()["detail"]
    assert detail["reason"] == "too_many_active_actions"
    assert detail["limit"] == 2


def test_console_sessions_are_limited(monkeypatch, busy_user):
    monkeypatch.setattr(engine_service, "_require_supabase_user_auth", lambda request: {
        "user_id": USER, "email": "pages@example.com",
    })

    response = TestClient(engine_service.app).post(
        "/v1/ac/generate-prompts",
        headers={"Authorization": "Bearer console-session"},
        json={"url": "example.com", "brand_name": "Example"},
    )

    _assert_busy(response)


@pytest.mark.parametrize(
    "path,body",
    [
        ("/v1/pages/content/serialize", {"url": "example.com"}),
        ("/v1/visibility/prompts/suggest", {"url": "example.com", "brand_name": "Example"}),
        ("/v1/content-intelligence/trends/discover", {"url": "example.com"}),
        ("/v1/content-intelligence/content/score", {"url": "example.com"}),
    ],
)
def test_api_and_console_callers_of_page_actions_are_limited(monkeypatch, busy_user, path, body):
    monkeypatch.setattr(engine_service, "_require_public_api_auth", lambda request, **kw: {"user_id": USER})

    response = TestClient(engine_service.app).post(path, headers={"Authorization": "Bearer any"}, json=body)

    _assert_busy(response)


def test_mcp_callers_are_limited(busy_user):
    response = TestClient(engine_service.app).post(
        "/v1/internal/mcp/pages/content/serialize",
        headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        json={"user_id": USER, "token_id": "tok-1", "url": "example.com"},
    )

    _assert_busy(response)


def test_a_slot_is_released_when_the_action_ends(monkeypatch):
    monkeypatch.setattr(engine_service, "_MAX_ACTIVE_PAGE_ACTIONS_PER_USER", 1)
    started, release = threading.Event(), threading.Event()
    calls = []

    @engine_service._limit_active_page_actions
    def action(supabase_client, user_info):
        calls.append(user_info["user_id"])
        started.set()
        release.wait(5)
        return "done"

    worker = threading.Thread(target=action, args=(None, {"user_id": USER}))
    worker.start()
    assert started.wait(5)
    with pytest.raises(engine_service.HTTPException) as busy:
        action(None, {"user_id": USER})
    assert busy.value.status_code == 429
    # Another account is not affected.
    release.set()
    worker.join(5)
    assert action(None, {"user_id": "someone-else"}) == "done"
    assert action(None, {"user_id": USER}) == "done"
    assert engine_service._active_page_actions_by_user.get(USER) is None

    def failing(supabase_client, user_info):
        raise RuntimeError("synthetic failure")

    with pytest.raises(RuntimeError):
        engine_service._limit_active_page_actions(failing)(None, {"user_id": USER})
    assert engine_service._active_page_actions_by_user.get(USER) is None


def test_zero_turns_the_limit_off(monkeypatch):
    monkeypatch.setattr(engine_service, "_MAX_ACTIVE_PAGE_ACTIONS_PER_USER", 0)
    engine_service._active_page_actions_by_user[USER] = 50
    try:
        assert engine_service._limit_active_page_actions(lambda c, u: "ran")(None, {"user_id": USER}) == "ran"
    finally:
        engine_service._active_page_actions_by_user.pop(USER, None)
