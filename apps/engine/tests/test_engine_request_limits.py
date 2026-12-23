"""Request limits, audit hygiene and self-hosting behavior of the engine API."""

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import api_security
import engine_service
from api_security import SUPPORTED_API_SCOPES, generate_api_key, hash_api_key
from tests.test_engine_service import (
    _FakeDatabase,
    _VisibilityFakeClient,
    _as_user,
    _normalize_public_test_url,
)

ENGINE_DIR = Path(__file__).resolve().parents[1]
USER_ID = "00000000-0000-4000-8000-000000000001"
KEY_ID = "00000000-0000-4000-8000-0000000000a1"
TEST_ID = "00000000-0000-4000-8000-0000000000b1"
PROFILE = {"id": USER_ID, "email": "user@example.com", "suspended_at": None, "suspended_reason": None}
INTERNAL = {"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET}


def _api_key_db(raw_key, **key_overrides):
    key_row = {
        "id": KEY_ID,
        "user_id": USER_ID,
        "name": "Automation",
        "key_hash": hash_api_key(raw_key),
        "scopes": ["tests:read", "runs:read"],
        "status": "active",
        "revoked_at": None,
        "expires_at": None,
    }
    key_row.update(key_overrides)
    test_row = {
        "id": TEST_ID,
        "user_id": USER_ID,
        "name": "Homepage",
        "url": "https://example.com",
        "test_type": "content_intelligence",
        "status": "active",
        "created_at": "2026-06-07T10:00:00+00:00",
    }
    return _FakeDatabase([test_row], profiles=[PROFILE], api_keys=[key_row])


def _signed_in(monkeypatch):
    _as_user(monkeypatch, USER_ID)
    return {"Authorization": "Bearer any-key"}


# --- H2: audit rows ---------------------------------------------------------


def test_unknown_api_keys_leave_no_audit_rows(monkeypatch):
    db = _api_key_db(generate_api_key())
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    client = TestClient(engine_service.app)
    unknown = {"Authorization": f"Bearer {generate_api_key()}"}

    for path in ["/v1/tests", f"/v1/tests/{TEST_ID}", "/v1/tests/" + "x" * 3000, "/v1/usage"]:
        assert client.get(path, headers=unknown).status_code == 401

    assert db.api_audit_events == []


@pytest.mark.parametrize("overrides,status", [
    ({"status": "revoked", "revoked_at": "2026-06-01T00:00:00+00:00"}, 403),
    ({"expires_at": "2020-01-01T00:00:00+00:00"}, 403),
    ({"scopes": ["runs:read"]}, 403),
])
def test_known_but_unusable_keys_are_audited_with_the_route_template(monkeypatch, overrides, status):
    raw_key = generate_api_key()
    db = _api_key_db(raw_key, **overrides)
    monkeypatch.setattr(engine_service, "get_database", lambda: db)

    response = TestClient(engine_service.app).get(
        f"/v1/tests/{TEST_ID}", headers={"Authorization": f"Bearer {raw_key}"}
    )

    assert response.status_code == status
    [row] = db.api_audit_events
    assert (row["key_id"], row["user_id"], row["success"]) == (KEY_ID, USER_ID, False)
    assert row["endpoint"] == "/v1/tests/{test_id}"


def test_a_key_that_keeps_being_refused_writes_one_audit_row_a_minute(monkeypatch):
    raw_key = generate_api_key()
    db = _api_key_db(raw_key, scopes=["tests:read"])
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    monkeypatch.setattr(api_security, "_rejection_audited_at", {})
    client = TestClient(engine_service.app)
    headers = {"Authorization": f"Bearer {raw_key}"}

    def refused(times):
        for _ in range(times):
            assert client.delete(f"/v1/tests/{TEST_ID}", headers=headers).status_code == 403
        return len([row for row in db.api_audit_events if not row["success"]])

    assert refused(5) == 1
    # Another reason is worth another row.
    db.api_keys[0].update(status="revoked", revoked_at="2026-01-01T00:00:00+00:00")
    assert refused(5) == 2
    for key in api_security._rejection_audited_at:
        api_security._rejection_audited_at[key] -= 61
    assert refused(5) == 3


def test_a_suspended_account_can_use_no_route_with_its_key(monkeypatch):
    raw_key = generate_api_key()
    db = _api_key_db(raw_key, scopes=list(SUPPORTED_API_SCOPES))
    db.profiles[USER_ID]["suspended_at"] = "2026-01-01T00:00:00+00:00"
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    # The shape of the request must not hide the answer.
    monkeypatch.setattr(engine_service, "API_KEY_RATE_LIMIT_PER_HOUR", 0)
    client = TestClient(engine_service.app)
    routes = [
        (method, re.sub(r"\{[a-z_]+\}", TEST_ID, route.path))
        for route in engine_service.app.routes
        if route.path.startswith("/v1/") and "/internal/" not in route.path and route.path != "/v1/scheduler/tick"
        for method in route.methods
    ]
    assert len(routes) >= 20

    def body(path):
        if "/tests" in path:
            return {"name": "x", "url": "https://example.com", "test_type": "content_intelligence"}
        return {"url": "https://example.com", "target_entity": "Example", "brand_name": "Example"}

    for method, path in routes:
        params = {"url": "https://example.com"} if method == "GET" else None
        answer = client.request(
            method, path, params=params, json=None if method in ("GET", "DELETE") else body(path),
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        assert (answer.status_code, answer.json()["detail"]) == (403, "Account suspended"), (method, path)


def test_audit_rows_store_route_templates_not_raw_paths(monkeypatch):
    raw_key = generate_api_key()
    db = _api_key_db(raw_key)
    monkeypatch.setattr(engine_service, "get_database", lambda: db)

    response = TestClient(engine_service.app).get(
        f"/v1/tests/{TEST_ID}", headers={"Authorization": f"Bearer {raw_key}"}
    )

    assert response.status_code == 200
    assert db.api_audit_events[-1]["endpoint"] == "/v1/tests/{test_id}"
    assert db.api_audit_events[-1]["success"] is True


def test_record_api_audit_event_caps_every_stored_field():
    rows = []
    db = SimpleNamespace(table=lambda name: SimpleNamespace(
        insert=lambda row: rows.append(row) or SimpleNamespace(execute=lambda: None)))

    api_security.record_api_audit_event(
        db,
        key_id=KEY_ID,
        user_id=USER_ID,
        endpoint="/" + "p" * 5000,
        method="POST" * 20,
        success=False,
        error_code="e" * 500,
        metadata={"blob": "m" * 10_000},
    )

    [row] = rows
    assert len(row["endpoint"]) == api_security.AUDIT_ENDPOINT_MAX_CHARS
    assert len(row["method"]) == api_security.AUDIT_METHOD_MAX_CHARS
    assert len(row["error_code"]) == api_security.AUDIT_ERROR_CODE_MAX_CHARS
    assert row["metadata"]["truncated"] is True
    assert api_security.bounded_audit_metadata({"required_scopes": ["tests:read"]}) == {
        "required_scopes": ["tests:read"]
    }


def test_security_events_ignore_forwarded_for_and_cap_sizes():
    inserted = []

    class _Table:
        def insert(self, row):
            inserted.append(row)
            return self

        def execute(self):
            return None

    db = SimpleNamespace(table=lambda name: _Table())
    request = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.7"),
        headers={"x-forwarded-for": "203.0.113.9", "user-agent": "u" * 5000},
    )

    engine_service._audit_security_event(
        db,
        "unsafe_url_rejected",
        url="https://example.com/" + "a" * 10_000,
        reason="r" * 2000,
        metadata={"blob": "m" * 10_000},
        request=request,
    )

    [row] = inserted
    assert row["ip_address"] == "198.51.100.7"
    assert len(row["url"]) == engine_service.MAX_URL_CHARS
    assert len(row["user_agent"]) == 256
    assert len(row["reason"]) == 500
    assert row["metadata"]["truncated"] is True


# --- H2: UUID path parameters ------------------------------------------------


@pytest.mark.parametrize("method,path", [
    ("post", "/v1/tests/not-a-uuid/run"),
    ("get", "/v1/tests/not-a-uuid"),
    ("get", "/v1/visibility/runs/not-a-uuid"),
    ("post", "/v1/visibility/runs/not-a-uuid/cancel"),
    ("get", "/v1/content-intelligence/runs/not-a-uuid"),
    ("patch", "/v1/tests/not-a-uuid"),
    ("delete", "/v1/tests/not-a-uuid"),
    ("get", "/v1/tests/" + "a" * 500),
])
def test_public_routes_refuse_non_uuid_ids_before_storage(monkeypatch, method, path):
    headers = _signed_in(monkeypatch)
    monkeypatch.setattr(engine_service, "get_database", lambda: pytest.fail("storage must not be reached"))

    body = {"json": {"name": "New name"}} if method == "patch" else {}
    response = getattr(TestClient(engine_service.app), method)(path, headers=headers, **body)

    assert response.status_code == 404


@pytest.mark.parametrize("path", [
    "/v1/internal/mcp/content-intelligence/runs/not-a-uuid/status",
    "/v1/internal/mcp/visibility/runs/not-a-uuid/status",
    "/v1/internal/mcp/visibility/runs/not-a-uuid/cancel",
    "/v1/internal/mcp/tests/not-a-uuid/results",
    "/v1/internal/mcp/runs/by-id/not-a-uuid",
    "/v1/internal/mcp/runs/not-a-uuid/prompt-response",
])
def test_internal_mcp_routes_refuse_non_uuid_ids_before_storage(monkeypatch, path):
    monkeypatch.setattr(engine_service, "get_database", lambda: pytest.fail("storage must not be reached"))

    response = TestClient(engine_service.app).post(path, json={"user_id": USER_ID}, headers=INTERNAL)

    assert response.status_code == 404


# --- H2: request body size ---------------------------------------------------


def test_oversized_request_bodies_get_413(monkeypatch):
    monkeypatch.setattr(engine_service, "get_database", lambda: pytest.fail("no work for an oversized body"))
    client = TestClient(engine_service.app)
    limit = engine_service.MAX_REQUEST_BODY_BYTES
    headers = {**INTERNAL, "content-type": "application/json"}

    declared = client.post(
        "/v1/internal/mcp/tests/list",
        content=b'{"user_id": "' + b"a" * limit + b'"}',
        headers=headers,
    )
    assert declared.status_code == 413
    assert declared.json() == {"detail": "Request body too large"}

    def chunks():
        for _ in range(3):
            yield b" " * (limit // 2)

    streamed = client.post("/v1/internal/mcp/tests/list", content=chunks(), headers=headers)
    assert streamed.status_code == 413


def test_413_responses_need_no_cors_settings():
    response = TestClient(engine_service.app).post(
        "/v1/visibility/runs",
        content=b"x" * (engine_service.MAX_REQUEST_BODY_BYTES + 1),
        headers={"origin": "http://localhost:3000", "content-type": "application/json"},
    )

    assert response.status_code == 413
    assert "access-control-allow-origin" not in response.headers


def test_bodies_under_the_limit_still_work(monkeypatch):
    db = _FakeDatabase([], profiles=[PROFILE])
    monkeypatch.setattr(engine_service, "get_database", lambda: db)

    response = TestClient(engine_service.app).post(
        "/v1/internal/mcp/tests/list", json={"user_id": USER_ID}, headers=INTERNAL
    )

    assert response.status_code == 200


def test_oversized_fields_are_rejected_before_storage(monkeypatch):
    headers = _signed_in(monkeypatch)
    monkeypatch.setattr(engine_service, "get_database", lambda: pytest.fail("storage must not be reached"))
    client = TestClient(engine_service.app)

    response = client.post("/v1/visibility/runs", headers=headers, json={
        "url": "https://example.com/" + "a" * 3000,
        "target_entity": "Acme Outdoor",
        "prompts": ["best tents"],
        "platforms": ["openai"],
    })
    assert response.status_code == 422

    response = client.post("/v1/visibility/runs", headers=headers, json={
        "url": "https://example.com",
        "target_entity": "Acme Outdoor",
        "prompts": ["best tents"],
        "platforms": ["openai"],
        "competitors": ["c" * 500],
    })
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["/v1/visibility/runs", "/v1/content-intelligence/runs"])
def test_run_lists_only_filter_by_a_status_that_exists(monkeypatch, path):
    headers = _signed_in(monkeypatch)
    monkeypatch.setattr(engine_service, "get_database", Mock(side_effect=AssertionError("storage was asked")))
    client = TestClient(engine_service.app, raise_server_exceptions=False)
    internal = path.replace("/v1/", "/v1/internal/mcp/") + "/list"

    for wrong in ("done", "queued\x00", "Queued "):
        assert client.get(path, params={"status": wrong}, headers=headers).status_code == 422
        assert client.post(internal, json={"user_id": USER_ID, "status": wrong}, headers=INTERNAL).status_code == 422
    # These pass the check and reach the storage.
    for good in ("", "partially_completed"):
        assert client.get(path, params={"status": good}, headers=headers).status_code == 500
        assert client.post(internal, json={"user_id": USER_ID, "status": good}, headers=INTERNAL).status_code == 500


@pytest.mark.parametrize("path", ["/v1/visibility/runs", "/v1/content-intelligence/runs"])
def test_idempotency_keys_are_plain_text(monkeypatch, path):
    headers = _signed_in(monkeypatch)
    monkeypatch.setattr(engine_service, "get_database", Mock(side_effect=AssertionError("storage was asked")))
    client = TestClient(engine_service.app)
    body = {"url": "https://example.com", "target_entity": "Example", "prompts": ["best tents?"], "platforms": ["openai"]}

    for wrong in ("a\x00b", "a\nb", "k" * 161):
        refused = client.post(path, json={**body, "idempotency_key": wrong}, headers=headers)
        assert refused.status_code == 422
        assert refused.json()["detail"][0]["loc"] == ["body", "idempotency_key"]
        internal = client.post(
            path.replace("/v1/", "/v1/internal/mcp/"),
            json={"user_id": USER_ID, **body, "idempotency_key": wrong}, headers=INTERNAL,
        )
        assert internal.status_code == 422


# --- CORS ------------------------------------------------------------------


def test_no_web_page_may_call_the_api_by_default():
    client = TestClient(engine_service.app)
    preflight = {"access-control-request-method": "GET", "access-control-request-headers": "authorization"}

    for origin in ["http://localhost:3000", "http://127.0.0.1:3000", "https://pages.example.com"]:
        answer = client.options("/v1/tests", headers={"origin": origin, **preflight})
        assert answer.status_code == 405
        assert "access-control-allow-origin" not in answer.headers


def test_only_configured_web_pages_may_call_the_api():
    script = """
import json
from fastapi.testclient import TestClient
import engine_service
client = TestClient(engine_service.app)
preflight = {"access-control-request-method": "GET", "access-control-request-headers": "authorization"}
print(json.dumps([
    client.options("/v1/tests", headers={"origin": origin, **preflight}).headers.get("access-control-allow-origin")
    for origin in ("https://pages.example.com", "http://localhost:3000")
]))
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ENGINE_DIR,
        env={
            "PATH": os.defpath,
            "HOME": os.environ.get("HOME", "/tmp"),
            "PYTHON_DOTENV_DISABLED": "1",
            "DATABASE_URL": "postgresql://sleepwalker@127.0.0.1:1/none",
            "ENGINE_CORS_ORIGINS": "https://pages.example.com",
        },
        capture_output=True, text=True, timeout=60, check=True,
    )
    assert json.loads(done.stdout.splitlines()[-1]) == ["https://pages.example.com", None]


def test_cors_origins_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ENGINE_CORS_ORIGINS", " https://pages.example.com , http://localhost:3000 ,")
    assert engine_service._env_list("ENGINE_CORS_ORIGINS") == ["https://pages.example.com", "http://localhost:3000"]
    monkeypatch.setenv("ENGINE_CORS_ORIGINS", " ")
    assert engine_service._env_list("ENGINE_CORS_ORIGINS") == []


# --- Provider keys and the model catalog -------------------------------------


def test_platform_keys_come_from_the_environment(monkeypatch):
    for name in engine_service.VISIBILITY_PLATFORM_KEY_ENV.values():
        monkeypatch.delenv(name, raising=False)
    assert engine_service._platforms_with_api_keys() == frozenset()

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("PERPLEXITY_API_KEY", "   ")
    monkeypatch.setenv("XAI_API_KEY", "xai-test")
    assert engine_service._platforms_with_api_keys() == frozenset({"openai", "grok"})


def test_model_catalog_lists_only_platforms_with_a_key(monkeypatch):
    headers = _signed_in(monkeypatch)
    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset({"openai", "perplexity"}))
    client = TestClient(engine_service.app)

    response = client.get("/v1/visibility/models", headers=headers)
    assert response.status_code == 200
    assert set(response.json()["platforms"]) == {"openai", "perplexity"}
    assert set(response.json()["roles"]) == {"openai", "perplexity"}

    internal = client.post("/v1/internal/mcp/visibility/models", json={"user_id": USER_ID}, headers=INTERNAL)
    assert internal.status_code == 200
    assert set(internal.json()["visibility_models"]["platforms"]) == {"openai", "perplexity"}

    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset())
    assert client.get("/v1/visibility/models", headers=headers).json() == {"platforms": {}, "roles": {}}


def test_visibility_runs_reject_platforms_without_a_key(monkeypatch):
    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset({"openai", "perplexity"}))
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    db = _VisibilityFakeClient(
        profiles=[PROFILE],
        credit_grants=[{"id": "grant", "user_id": USER_ID, "remaining_credit_units": "100"}],
    )

    matrix = engine_service.VisibilityRunCreateRequest(
        url="https://example.com",
        target_entity="Acme Outdoor",
        prompts=["best tents"],
        platforms=["openai", "Gemini"],
    )
    with pytest.raises(engine_service.HTTPException) as failure:
        engine_service._create_visibility_run_for_user(db, {"user_id": USER_ID}, matrix)
    assert failure.value.status_code == 400
    assert failure.value.detail["reason"] == "platform_not_configured"
    assert failure.value.detail["platforms"] == ["gemini"]
    assert "GEMINI_API_KEY" in failure.value.detail["message"]

    probes = engine_service.VisibilityRunCreateRequest(
        url="https://example.com",
        target_entity="Acme Outdoor",
        probes=[{"prompt": "best tents", "platform": "xai"}],
    )
    with pytest.raises(engine_service.HTTPException) as failure:
        engine_service._create_visibility_run_for_user(db, {"user_id": USER_ID}, probes)
    assert failure.value.detail["platforms"] == ["grok"]
    assert db.tables["visibility_runs"] == []
    assert db.tables["action_decisions"] == []
    assert db.rpc_calls == []

    allowed = engine_service.VisibilityRunCreateRequest(
        url="https://example.com",
        target_entity="Acme Outdoor",
        prompts=["best tents"],
        platforms=["chatgpt", "perplexity"],
    )
    created = engine_service._create_visibility_run_for_user(db, {"user_id": USER_ID}, allowed)
    assert created.platform_count == 2


def test_saved_visibility_test_run_rejects_platforms_without_a_key(monkeypatch):
    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset({"perplexity"}))
    monkeypatch.setattr(engine_service, "_normalize_url", _normalize_public_test_url)
    _as_user(monkeypatch, USER_ID)
    monkeypatch.setattr(engine_service, "_reserve_managed_run_credits", lambda *a, **kw: pytest.fail("no credits reserved"))
    db = _FakeDatabase([{
        "id": TEST_ID,
        "user_id": USER_ID,
        "url": "https://example.com",
        "test_type": "ai_citations",
        "brand_name": "Acme Outdoor",
        "prompts": ["best tents"],
        "ai_platforms": "perplexity,openai",
    }], profiles=[PROFILE])
    monkeypatch.setattr(engine_service, "get_database", lambda: db)

    response = TestClient(engine_service.app).post(f"/v1/tests/{TEST_ID}/run")

    assert response.status_code == 400
    assert response.json()["detail"]["platforms"] == ["openai"]
    assert db.run_inserts == []


# --- Audit retention ---------------------------------------------------------


def test_audit_pruning_runs_at_most_once_a_day(monkeypatch):
    calls = []
    db = SimpleNamespace(rpc=lambda name, params: calls.append((name, params)) or SimpleNamespace(
        execute=lambda: SimpleNamespace(data=12)))
    monkeypatch.setattr(engine_service, "_last_audit_prune_at", None)
    monkeypatch.setattr(engine_service, "AUDIT_RETENTION_DAYS", 30)

    engine_service._maybe_prune_audit_events(db)
    engine_service._maybe_prune_audit_events(db)
    assert calls == [("prune_audit_events", {"p_keep_days": 30})]

    monkeypatch.setattr(engine_service, "_last_audit_prune_at", engine_service.time.monotonic() - 24 * 3600 - 1)
    engine_service._maybe_prune_audit_events(db)
    assert len(calls) == 2


def test_audit_pruning_is_best_effort_and_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(engine_service, "_last_audit_prune_at", None)
    failing = SimpleNamespace(rpc=Mock(side_effect=RuntimeError("function missing")))
    engine_service._maybe_prune_audit_events(failing)
    engine_service._maybe_prune_audit_events(failing)
    failing.rpc.assert_called_once()

    monkeypatch.setattr(engine_service, "_last_audit_prune_at", None)
    monkeypatch.setattr(engine_service, "AUDIT_RETENTION_DAYS", 0)
    switched_off = SimpleNamespace(rpc=Mock())
    engine_service._maybe_prune_audit_events(switched_off)
    switched_off.rpc.assert_not_called()


def test_scheduler_tick_prunes_audit_events(monkeypatch):
    calls = []

    def rpc(name, params):
        calls.append(name)
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=None if name == "claim_due_scheduled_test" else 0))

    monkeypatch.setattr(engine_service, "get_database", lambda: SimpleNamespace(rpc=rpc))
    monkeypatch.setattr(engine_service, "_cleanup_old_run_dirs", lambda: None)
    monkeypatch.setattr(engine_service, "_last_audit_prune_at", None)

    response = TestClient(engine_service.app).post(
        "/v1/scheduler/tick", headers={"x-scheduler-secret": engine_service.SCHEDULER_SECRET}
    )

    assert response.status_code == 200
    assert calls == [
        "close_interrupted_scheduled_tests",
        "release_interrupted_actions",
        "reconcile_credit_settlements",
        "claim_due_scheduled_test",
        "prune_audit_events",
    ]


# --- Files, logs and hosted defaults -------------------------------------------


def test_run_dir_defaults_to_the_temp_dir_and_sanitizes_segments(monkeypatch, tmp_path):
    monkeypatch.delenv("SW_OUTPUT_BASE", raising=False)
    assert engine_service._run_output_base() == os.path.join(tempfile.gettempdir(), "sleepwalker-output")

    monkeypatch.setenv("SW_OUTPUT_BASE", str(tmp_path))
    run_dir = Path(engine_service._build_run_dir("https://example.com:8443/page", "../../etc/passwd"))

    assert run_dir.resolve().is_relative_to(tmp_path.resolve())
    assert run_dir.parent.name == "example.com"
    assert run_dir.parent.parent.name == "default"
    assert ".." not in run_dir.name and "/" not in run_dir.name
    # A second run in the same second gets a directory of its own, and the cleanup knows both.
    other = Path(engine_service._build_run_dir("https://example.com:8443/page", "../../etc/passwd"))
    assert other != run_dir and other.parent == run_dir.parent
    for path in (run_dir, other):
        assert path.is_dir() and path.stat().st_mode & 0o077 == 0
        assert engine_service.datetime.strptime(path.name[:15], "%Y%m%d_%H%M%S")


def test_logging_goes_to_stdout_unless_a_log_file_is_set(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(engine_service.logging, "basicConfig", lambda **kwargs: captured.update(kwargs))

    monkeypatch.delenv("SW_LOG_FILE", raising=False)
    engine_service._configure_logging()
    assert [type(handler) for handler in captured["handlers"]] == [logging.StreamHandler]

    monkeypatch.setenv("SW_LOG_FILE", str(tmp_path / "logs" / "engine.log"))
    engine_service._configure_logging()
    file_handlers = [handler for handler in captured["handlers"] if isinstance(handler, logging.FileHandler)]
    assert len(file_handlers) == 1
    for handler in captured["handlers"]:
        handler.close()

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_suspension_logs_name_account_ids_not_emails(caplog):
    suspended = _FakeDatabase([], profiles=[{
        "id": USER_ID,
        "email": "person@example.com",
        "suspended_at": "2026-05-19T16:00:00+00:00",
        "suspended_reason": "abuse",
    }])

    with caplog.at_level(logging.INFO), pytest.raises(engine_service.HTTPException):
        engine_service._enforce_profile_not_suspended(suspended, USER_ID)

    assert USER_ID in caplog.text
    assert "person@example.com" not in caplog.text



def test_engine_files_hold_no_hosted_service_defaults():
    # Built from parts so this guard does not itself contain the hosts.
    hosted = ("sleepwalker" + ".ai", "on" + "render" + ".com")
    skipped = {".venv", "tests", "__pycache__", "vendor"}
    checked = 0
    for path in sorted(ENGINE_DIR.rglob("*.py")):
        if skipped & set(path.relative_to(ENGINE_DIR).parts):
            continue
        checked += 1
        text = path.read_text(encoding="utf-8")
        for host in hosted:
            assert host not in text, (str(path.relative_to(ENGINE_DIR)), host)
    assert checked > 20
