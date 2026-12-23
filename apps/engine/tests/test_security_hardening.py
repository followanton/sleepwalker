import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import engine_service
from api_security import generate_api_key, hash_api_key
from mcp_security import generate_mcp_token
from tests.conftest import TEST_SHARED_SECRETS
from tests.test_engine_service import _FakeDatabase

ENGINE_DIR = Path(__file__).resolve().parents[1]


def _run_engine_import(cases):
    """Import engine_service in a clean interpreter once per environment case.

    Returns, per case, the startup error message or None when the import works.
    """

    script = r"""
import importlib, json, os, sys
base = json.loads(sys.argv[1])
cases = json.loads(sys.argv[2])
results = []
for extra in cases:
    os.environ.clear()
    os.environ.update(base)
    os.environ.update(extra)
    for name in ("engine_service", "notifications"):
        sys.modules.pop(name, None)
    try:
        importlib.import_module("engine_service")
    except RuntimeError as exc:
        results.append(str(exc))
    else:
        results.append(None)
print(json.dumps(results))
"""
    base = {
        "HOME": os.environ.get("HOME", "/tmp"),
        "PATH": os.defpath,
        "PYTHON_DOTENV_DISABLED": "1",
    }
    completed = subprocess.run(
        [sys.executable, "-c", script, json.dumps(base), json.dumps(cases)],
        cwd=ENGINE_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_engine_refuses_to_start_with_missing_or_weak_configuration():
    required = {"DATABASE_URL": "postgresql://sleepwalker:pass-word@db:5432/sleepwalker"}
    results = _run_engine_import([
        {},
        {"DATABASE_URL": "mysql://sleepwalker:pass-word@db/sleepwalker"},
        {"DATABASE_URL": "postgresql://sleepwalker:pass word@db:x/sleepwalker"},
        {**required, "SCHEDULER_SECRET": "test-secret"},
        {**required, "VISIBILITY_WORKER_SECRET": "generate_a_long_random_secret_here_please_now"},
        {**required, "ENGINE_INTERNAL_MCP_SECRET": "ab" * 20},
        {**required, "SMTP_HOST": "smtp.example.com"},
        {**required, **TEST_SHARED_SECRETS},
    ])

    assert "DATABASE_URL is not set" in results[0]
    assert "must start with postgresql://" in results[1]
    assert "DATABASE_URL is not a valid PostgreSQL address" in results[2]
    assert not any("pass" in text and "pass-word" in text or "pass word" in text for text in results[:3])
    assert results[3].startswith("SCHEDULER_SECRET must be at least 32 characters")
    assert results[4].startswith("VISIBILITY_WORKER_SECRET looks like a placeholder")
    assert results[5].startswith("ENGINE_INTERNAL_MCP_SECRET is not random enough")
    assert results[6] == "SMTP_FROM is required when SMTP_HOST is set"
    assert results[7] is None


def test_self_hosting_defaults():
    # conftest clears these variables, so the module holds its code defaults.
    assert engine_service.ENABLE_VISIBILITY_ACTION_ENDPOINTS is True
    assert engine_service.ENABLE_TOOLBOX_ACTION_ENDPOINTS is True
    assert engine_service.ENABLE_VISIBILITY_PROBE_WORKER is True
    # Credits are a hard limit unless the operator turns enforcement off.
    assert engine_service.ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT is True
    assert engine_service.ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT is True
    assert engine_service.ENABLE_API_DOCS is False
    assert engine_service.ENGINE_CORS_ORIGINS == []
    assert engine_service.MAX_REQUEST_BODY_BYTES == 2 * 1024 * 1024
    assert engine_service.AUDIT_RETENTION_DAYS == 90
    assert engine_service._get_referer_header() is None


def test_removed_auth_switches_are_gone():
    for name in (
        "SUPABASE_URL",
        "SUPABASE_JWT_SECRET",
        "_validate_supabase_jwt",
        "_require_supabase_user_auth",
        "ENGINE_TOKEN",
        "ENGINE_ALLOW_LEGACY_TOKEN",
        "ENGINE_REQUIRE_AUTH",
        "_validate_legacy_token",
        "_require_engine_auth",
        "_blocked_user_ids",
        "_is_blocked_user",
    ):
        assert not hasattr(engine_service, name), name


@pytest.mark.parametrize("path,header,attribute", [
    ("/v1/scheduler/tick", "x-scheduler-secret", "SCHEDULER_SECRET"),
    ("/v1/internal/visibility/probes/process", "x-visibility-worker-secret", "VISIBILITY_WORKER_SECRET"),
    ("/v1/internal/mcp/tests/list", "x-internal-mcp-secret", "ENGINE_INTERNAL_MCP_SECRET"),
])
def test_shared_secrets_are_compared_in_constant_time(monkeypatch, path, header, attribute):
    compared = []
    real_compare = engine_service.hmac.compare_digest

    def recording_compare(left, right):
        compared.append((type(left), type(right)))
        return real_compare(left, right)

    monkeypatch.setattr(engine_service.hmac, "compare_digest", recording_compare)
    monkeypatch.setattr(engine_service, "get_database", lambda: pytest.fail("no work without a valid secret"))
    monkeypatch.setattr(engine_service, "_scheduler_tick_locked", lambda: pytest.fail("no tick without a valid secret"))
    body = {"worker_id": "worker-1"} if "probes" in path else {"user_id": "user-1"}
    client = TestClient(engine_service.app)

    configured = getattr(engine_service, attribute)
    for supplied in [configured[:-1] + "0", "wrong", configured.upper()]:
        response = client.post(path, json=body, headers={header: supplied})
        assert response.status_code == 401, supplied
    assert client.post(path, json=body).status_code == 401
    # A non-ASCII header value must be refused, not crash the comparison.
    response = client.post(path, json=body, headers={header: "secrét".encode("latin-1")})
    assert response.status_code == 401
    assert compared and all(kinds == (bytes, bytes) for kinds in compared)

    monkeypatch.setattr(engine_service, attribute, "")
    assert client.post(path, json=body, headers={header: configured}).status_code == 500


def test_only_api_keys_open_the_api(monkeypatch):
    api_key, mcp_token = generate_api_key(), generate_mcp_token()
    account = "00000000-0000-4000-8000-000000000001"
    db = _FakeDatabase([], profiles=[{"id": account, "email": None, "suspended_at": None, "suspended_reason": None}], api_keys=[{
        "id": "00000000-0000-4000-8000-0000000000a1", "user_id": account, "name": "Key", "status": "active",
        "key_hash": hash_api_key(api_key), "scopes": ["tests:read"], "revoked_at": None, "expires_at": None,
    }])
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    client = TestClient(engine_service.app)

    assert client.get("/v1/tests", headers={"Authorization": f"Bearer {api_key}"}).status_code == 200
    # Built from parts, so that secret scanners do not take it for a real token.
    web_token = ".".join(("eyJhbGciOiJub25l" + "In0", "eyJzdWIiOiIw" + "MDAwMDAwMCJ9", ""))
    for refused in (f"Bearer {mcp_token}", f"Bearer {web_token}", f"Basic {api_key}", api_key, "Bearer", ""):
        assert client.get("/v1/tests", headers={"Authorization": refused}).status_code == 401, refused[:12]
    assert client.get("/v1/tests").status_code == 401
    assert client.get("/v1/tests", params={"api_key": api_key}).status_code == 401


def test_a_provider_key_in_an_error_is_never_stored_or_returned(monkeypatch):
    key = "sk-proj-" + "Ab3dEf6hIj9k" * 4
    monkeypatch.setenv("OPENAI_API_KEY", key)
    error = f"401 Unauthorized for https://api.example/v1?key={key}"
    texts = []

    def keep(*args, **kwargs):
        texts.append(str((args, kwargs)))
        return {}

    monkeypatch.setattr(engine_service, "_update_owned_content_run", keep)
    monkeypatch.setattr(engine_service, "_settle_standalone_content_run_credits", keep)
    monkeypatch.setattr(engine_service, "_settle_one_off_action_credits", keep)
    engine_service._fail_content_run(None, {"id": "run"}, worker_id="worker", message=error)
    engine_service._fail_standalone_content_run(
        None, {"id": "run", "metadata": {"credits_enforced": True}}, worker_id="worker", message=error
    )
    engine_service._release_one_off_action_credits(None, {"action_decision_id": "id"}, reason="failed", error=error)
    probe = engine_service._visibility_probe_execution_error({"id": "probe", "platform": "openai"}, message=error)
    texts.append(probe["result"]["error_message"])

    assert len(texts) == 5
    for text in texts:
        assert "401 Unauthorized" in text and "[redacted]" in text
        assert key[:16] not in text
