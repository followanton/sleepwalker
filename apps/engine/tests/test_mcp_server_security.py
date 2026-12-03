"""Security hardening of the MCP server.

Covers startup secret checks, constant-time comparisons, OAuth client binding,
bounded audit rows, ID validation before engine calls, blocking work kept off
the event loop, page security headers, local defaults and the sign-up flow.
"""

import asyncio
import base64
import hashlib
import importlib
import json
import os
import re
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

import mcp_tools
from mcp_security import (
    AUDIT_METADATA_MAX_BYTES,
    AUDIT_METADATA_MAX_STRING_CHARS,
    McpTokenRecord,
    sanitize_audit_metadata,
)
from secret_policy import WeakSecretError
from tests.test_mcp_server import _FakeHttpResponse, _FakeMcpClient, _pkce_challenge

CLAUDE_REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
CIMD_CLIENT_ID = "https://claude.ai/oauth/mcp-oauth-client-metadata"
RUN_ID = "44444444-4444-4444-8444-444444444444"
STRONG_CLIENT_SECRET = hashlib.sha256(b"offline mcp oauth client secret").hexdigest()


@pytest.fixture
def reload_server(monkeypatch):
    """Reload mcp_server_cloud with environment overrides; restore it afterwards."""

    import mcp_server_cloud

    saved = dict(os.environ)
    touched = set()

    def reload(**env):
        for name, value in env.items():
            touched.add(name)
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        return importlib.reload(mcp_server_cloud)

    yield reload
    for name in touched:
        if name in saved:
            monkeypatch.setenv(name, saved[name])
        else:
            monkeypatch.delenv(name, raising=False)
    importlib.reload(mcp_server_cloud)


@pytest.fixture
def server(monkeypatch):
    """The MCP server with one configured confidential OAuth client.

    Tool functions called directly run on the server's runtime, as they do
    behind its /mcp endpoint.
    """

    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_REDIRECT_URIS", [CLAUDE_REDIRECT_URI])
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CLIENT_SECRET", STRONG_CLIENT_SECRET)
    monkeypatch.setattr(mcp_server_cloud, "_oauth_authorization_codes", {})
    # Sign-in attempt counts live in module memory; every test starts empty.
    monkeypatch.setattr(mcp_server_cloud, "_oauth_login_address_attempts", {})
    monkeypatch.setattr(mcp_server_cloud, "_oauth_login_account_failures", {})
    with mcp_tools.use_runtime(mcp_server_cloud.mcp_app.tool_runtime):
        yield mcp_server_cloud


def _authorize_params(server, verifier="a" * 64, **overrides):
    params = {
        "response_type": "code",
        "client_id": server.MCP_OAUTH_CLIENT_ID,
        "redirect_uri": CLAUDE_REDIRECT_URI,
        "resource": server.MCP_RESOURCE_URL,
        "scope": "tests:read runs:read",
        "state": "state-1",
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    params.update(overrides)
    return params


def _issue_code(server, monkeypatch, client, verifier, user_id="user-1"):
    fake_db = _FakeMcpClient(profiles=[{"id": user_id, "suspended_at": None}])
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(
        server,
        "_authenticate_sleepwalker_user",
        lambda email, password: server.OAuthUserRecord(user_id=user_id, email=email),
    )
    resp = client.post(
        "/oauth/authorize",
        data={**_authorize_params(server, verifier), "email": "user@example.com", "password": "pw"},
        follow_redirects=False,
    )
    assert resp.status_code == 302, resp.text
    return parse_qs(urlparse(resp.headers["location"]).query)["code"][0], fake_db


def _token_form(server, code, verifier, **overrides):
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": CLAUDE_REDIRECT_URI,
        "resource": server.MCP_RESOURCE_URL,
        "client_id": server.MCP_OAUTH_CLIENT_ID,
        "client_secret": STRONG_CLIENT_SECRET,
        "code_verifier": verifier,
    }
    form.update(overrides)
    return {key: value for key, value in form.items() if value is not None}


def _token_ctx(server):
    return McpTokenRecord(
        token_id="token-1",
        user_id="user-1",
        name="Test token",
        scopes=tuple(server.MCP_OAUTH_SUPPORTED_SCOPES),
    )


def _assert_off_event_loop():
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    raise AssertionError("a blocking call ran on the event loop")


# Shared secrets -------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [None, "", "short", "replace-with-a-long-random-secret-value-0000", "a" * 64],
)
def test_mcp_server_refuses_missing_or_weak_internal_secret(reload_server, value):
    with pytest.raises(WeakSecretError):
        reload_server(ENGINE_INTERNAL_MCP_SECRET=value)


def test_mcp_server_refuses_weak_oauth_client_secret(reload_server):
    with pytest.raises(WeakSecretError):
        reload_server(MCP_OAUTH_CLIENT_SECRET="test-client-secret")


def test_mcp_server_accepts_strong_secrets(reload_server):
    module = reload_server(MCP_OAUTH_CLIENT_SECRET=STRONG_CLIENT_SECRET)
    assert module.MCP_OAUTH_CLIENT_SECRET == STRONG_CLIENT_SECRET


def test_client_secret_checks_use_constant_time_comparison(server, monkeypatch):
    seen = []
    real_compare = server.hmac.compare_digest

    def spy(left, right):
        seen.append((type(left), type(right)))
        return real_compare(left, right)

    monkeypatch.setattr(server.hmac, "compare_digest", spy)
    client_id = server.MCP_OAUTH_CLIENT_ID

    assert server._validate_oauth_client({"client_id": client_id, "client_secret": STRONG_CLIENT_SECRET}, None) == client_id
    assert server._validate_oauth_client({"client_id": client_id, "client_secret": "wrong"}, None) is None
    assert server._validate_oauth_client({"client_id": client_id, "client_secret": "p\u00e4ssw\u00f6rd"}, None) is None
    assert seen and all(pair == (bytes, bytes) for pair in seen)


def test_token_endpoint_handles_non_ascii_input_without_server_error(server, monkeypatch):
    client = TestClient(server.app)
    resp = client.post(
        "/oauth/token",
        data=_token_form(server, "code", "v" * 64, client_secret="p\u00e4ssw\u00f6rd"),
    )
    assert resp.status_code == 401
    assert resp.json()["error"] == "invalid_client"

    verifier = "v" * 64
    code, _ = _issue_code(server, monkeypatch, client, verifier)
    resp = client.post("/oauth/token", data=_token_form(server, code, "\u00e4" * 64))
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


# OAuth client binding --------------------------------------------------------


def test_token_endpoint_binds_the_code_to_the_authenticated_client(server, monkeypatch):
    client = TestClient(server.app)
    verifier = "v" * 64
    code, fake_db = _issue_code(server, monkeypatch, client, verifier)

    # Basic auth names one client while the form names another: rejected
    # before the code is looked up.
    other = base64.b64encode(b"another-client:").decode()
    mixed = client.post(
        "/oauth/token",
        data=_token_form(server, code, verifier, client_secret=None),
        headers={"Authorization": f"Basic {other}"},
    )
    assert mixed.status_code == 401
    assert fake_db.oauth_codes[-1]["consumed_at"] is None

    # Basic auth alone (no client_id in the form) is a valid way to authenticate.
    basic = base64.b64encode(f"{server.MCP_OAUTH_CLIENT_ID}:{STRONG_CLIENT_SECRET}".encode()).decode()
    ok = client.post(
        "/oauth/token",
        data=_token_form(server, code, verifier, client_id=None, client_secret=None),
        headers={"Authorization": f"Basic {basic}"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.headers["cache-control"] == "no-store"
    assert ok.headers["pragma"] == "no-cache"


def test_another_authenticated_client_cannot_redeem_the_code(server, monkeypatch):
    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    monkeypatch.setenv("MCP_OAUTH_CIMD_ALLOWED_HOSTS", "claude.ai")
    client = TestClient(server.app)
    verifier = "v" * 64
    code, _ = _issue_code(server, monkeypatch, client, verifier)

    def fake_download(url, _max_bytes):
        assert url == CIMD_CLIENT_ID
        return json.dumps({
            "client_id": CIMD_CLIENT_ID,
            "redirect_uris": [CLAUDE_REDIRECT_URI],
            "token_endpoint_auth_method": "none",
        }).encode("utf-8")

    monkeypatch.setattr(server, "_download_cimd_metadata", fake_download)
    resp = client.post(
        "/oauth/token",
        data=_token_form(server, code, verifier, client_id=CIMD_CLIENT_ID, client_secret=None),
    )
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_grant"


def test_authorize_requires_a_well_formed_s256_challenge(server):
    client = TestClient(server.app)
    for challenge in ("short", "x" * 44, "a" * 42 + "!"):
        resp = client.get("/oauth/authorize", params=_authorize_params(server, code_challenge=challenge))
        assert resp.status_code == 400
        assert resp.json()["error"] == "invalid_pkce"


def test_oauth_form_bodies_are_size_limited(server):
    client = TestClient(server.app)
    body = b"grant_type=" + b"x" * (70 * 1024)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    assert client.post("/oauth/token", content=body, headers=headers).status_code == 413
    assert client.post("/oauth/authorize", content=body, headers=headers).status_code == 413


# Audit rows ----------------------------------------------------------------


def test_audit_metadata_is_bounded_and_free_of_credentials():
    clean = sanitize_audit_metadata({
        "url": "https://someone:hunter2-pass@example.com/page?access_token=tok-12345&page=2",
        "brand_name": "B" * 10_000,
        "api_token": "should-not-be-stored",
        "note": "sw_mcp_live_" + "z" * 40,
        "header": "Bearer abc.def.ghi",
        "models": {"openai": "latest", "gemini": "default"},
        "prompt_count": 3,
    })
    encoded = json.dumps(clean)

    for secret in ("hunter2-pass", "tok-12345", "should-not-be-stored", "sw_mcp_live_", "abc.def.ghi"):
        assert secret not in encoded
    assert "page=2" in clean["url"]
    assert len(clean["brand_name"]) == AUDIT_METADATA_MAX_STRING_CHARS
    assert clean["models"] == {"openai": "latest", "gemini": "default"}
    assert clean["prompt_count"] == 3


def test_oversized_audit_metadata_keeps_only_small_fields():
    clean = sanitize_audit_metadata({
        "models": {f"platform-{index}": "m" * 500 for index in range(100)},
        "prompt_count": 7,
    })
    assert clean == {"prompt_count": 7, "truncated": True}


def test_tool_call_audit_rows_store_capped_arguments(server, monkeypatch):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(server, "_call_engine_internal", lambda path, payload: {"ok": True})

    async def call():
        server._current_mcp_token.set(_token_ctx(server))
        return await mcp_tools.suggest_sleepwalker_visibility_prompts(
            url="https://example.com/" + "p" * 50_000,
            brand_name="B" * 50_000,
        )

    assert asyncio.run(call()) == {"ok": True}
    row = fake_db.audit_events[-1]
    assert row["tool_name"] == "suggest_sleepwalker_visibility_prompts"
    assert len(json.dumps(row["metadata"]).encode()) <= AUDIT_METADATA_MAX_BYTES
    assert all(len(value) <= AUDIT_METADATA_MAX_STRING_CHARS for value in row["metadata"].values() if isinstance(value, str))


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer invalid"}, {"Authorization": "Bearer sw_mcp_live_" + "x" * 40}],
)
def test_unauthenticated_mcp_requests_write_no_audit_rows(server, monkeypatch, headers):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)

    resp = TestClient(server.app).post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers=headers,
    )

    assert resp.status_code == 401
    assert fake_db.audit_events == []


# IDs in engine paths -------------------------------------------------------


@pytest.mark.parametrize(
    "tool,kwargs",
    [
        ("cancel_sleepwalker_visibility_run", {"run_id": f"../visibility/runs/{RUN_ID}/cancel#"}),
        ("get_sleepwalker_visibility_run_status", {"run_id": "x/../../tests"}),
        ("get_sleepwalker_content_run_status", {"run_id": "%2e%2e"}),
        ("get_sleepwalker_run_result", {"run_id": "run 1"}),
        ("get_sleepwalker_prompt_response", {"run_id": f"{RUN_ID}/x"}),
        ("get_sleepwalker_test_results", {"test_id": "../../runs/summaries"}),
        ("get_sleepwalker_consistent_recommendations", {"test_id": "not-a-uuid"}),
        ("get_sleepwalker_summaries", {"test_id": "x" * 500}),
        ("create_sleepwalker_content_run", {"test_id": "nope"}),
        ("list_sleepwalker_visibility_runs", {"starting_after": "nope"}),
        ("list_sleepwalker_content_runs", {"starting_after": "nope"}),
    ],
)
def test_invalid_ids_never_reach_the_engine_or_the_audit_log(server, monkeypatch, tool, kwargs):
    engine_calls = []
    guarded_calls = []

    async def fake_guard(*args, **_kwargs):
        guarded_calls.append(args)

    monkeypatch.setattr(server, "_call_engine_internal", lambda path, payload: engine_calls.append(path))
    monkeypatch.setattr(server, "_call_tool_guarded", fake_guard)

    with pytest.raises(ValueError, match="must be a UUID"):
        asyncio.run(getattr(mcp_tools, tool)(**kwargs))
    assert engine_calls == []
    assert guarded_calls == []


def test_engine_paths_use_canonical_ids(server, monkeypatch):
    engine_calls = []

    async def fake_guard(_tool_name, _scope, fn, _metadata=None):
        return fn(_token_ctx(server), None)

    def fake_engine(path, payload):
        engine_calls.append(path)
        return {"ok": True}

    monkeypatch.setattr(server, "_call_tool_guarded", fake_guard)
    monkeypatch.setattr(server, "_call_engine_internal", fake_engine)

    asyncio.run(mcp_tools.get_sleepwalker_run_result(run_id="{" + RUN_ID.upper() + "}"))
    asyncio.run(mcp_tools.cancel_sleepwalker_visibility_run(run_id=RUN_ID.replace("-", "")))

    assert engine_calls == [
        f"/v1/internal/mcp/runs/by-id/{RUN_ID}",
        f"/v1/internal/mcp/visibility/runs/{RUN_ID}/cancel",
    ]


# Blocking work stays off the event loop -----------------------------------


def test_tool_calls_run_blocking_work_off_the_event_loop(server, monkeypatch):
    fake_db = _FakeMcpClient()
    seen = []

    def get_client():
        _assert_off_event_loop()
        seen.append("database")
        return fake_db

    def engine(path, payload):
        _assert_off_event_loop()
        seen.append("engine")
        return {"tests": []}

    monkeypatch.setattr(server, "_get_supabase_client", get_client)
    monkeypatch.setattr(server, "_call_engine_internal", engine)

    async def call():
        server._current_mcp_token.set(_token_ctx(server))
        return await mcp_tools.list_sleepwalker_tests()

    assert asyncio.run(call()) == {"tests": []}
    assert seen == ["database", "engine"]
    assert fake_db.audit_events[-1]["success"] is True


def test_bearer_token_lookup_runs_off_the_event_loop(server, monkeypatch):
    calls = []

    def validate(_client, token, **_kwargs):
        _assert_off_event_loop()
        calls.append(token)
        raise server.McpAuthError("Invalid MCP bearer token")

    monkeypatch.setattr(server, "_get_supabase_client", lambda: _FakeMcpClient())
    monkeypatch.setattr(server, "validate_mcp_token", validate)
    token = "sw_mcp_live_" + "y" * 40

    resp = TestClient(server.app).post("/mcp", json={}, headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 401
    assert calls == [token]


def test_oauth_login_runs_off_the_event_loop(server, monkeypatch):
    fake_db = _FakeMcpClient(profiles=[{"id": "user-1", "suspended_at": None}])
    calls = []

    def authenticate(email, password):
        _assert_off_event_loop()
        calls.append(email)
        return server.OAuthUserRecord(user_id="user-1", email=email)

    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(server, "_authenticate_sleepwalker_user", authenticate)

    resp = TestClient(server.app).post(
        "/oauth/authorize",
        data={**_authorize_params(server), "email": "user@example.com", "password": "pw"},
        follow_redirects=False,
    )

    assert resp.status_code == 302
    assert calls == ["user@example.com"]


# Pages: security headers, no hosted links ---------------------------------


def _style_hash(page: str) -> str:
    css = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    return "sha256-" + base64.b64encode(hashlib.sha256(css.encode("utf-8")).digest()).decode("ascii")


def _assert_html_security_headers(resp):
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "no-store"
    csp = resp.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "base-uri 'none'" in csp
    assert "unsafe-inline" not in csp
    return csp


@pytest.mark.parametrize("mode", ["login", "signup", "verify"])
def test_login_and_consent_pages_send_strict_security_headers(server, monkeypatch, mode):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)
    resp = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server, auth_mode=mode))

    assert resp.status_code == 200
    csp = _assert_html_security_headers(resp)
    assert f"style-src '{_style_hash(resp.text)}'" in csp
    assert "form-action 'self' https://claude.ai" in csp
    assert "img-src 'self'" in csp
    assert "<script" not in resp.text


def test_loopback_redirect_origin_is_allowed_as_form_target(server, monkeypatch):
    monkeypatch.setattr(server, "MCP_OAUTH_REDIRECT_URIS", ["http://127.0.0.1:*"])

    resp = TestClient(server.app).get(
        "/oauth/authorize",
        params=_authorize_params(server, redirect_uri="http://127.0.0.1:48129/oauth/callback"),
    )

    assert resp.status_code == 200
    assert "form-action 'self' http://127.0.0.1:48129" in resp.headers["content-security-policy"]


def test_root_html_page_sends_security_headers(server):
    resp = TestClient(server.app).get("/", headers={"Accept": "text/html"})

    assert resp.status_code == 200
    csp = _assert_html_security_headers(resp)
    assert "form-action 'none'" in csp
    assert 'href="/favicon.svg"' in resp.text


def test_error_and_token_responses_are_never_cached(server):
    client = TestClient(server.app)

    token = client.post("/oauth/token", data={"grant_type": "password"})
    assert token.status_code == 400
    assert token.headers["cache-control"] == "no-store"
    assert token.headers["pragma"] == "no-cache"

    authorize = client.get("/oauth/authorize", params=_authorize_params(server, redirect_uri="https://evil.example/cb"))
    assert authorize.status_code == 400
    assert authorize.headers["cache-control"] == "no-store"


def test_pages_link_no_hosted_service_and_glama_claim_is_gone(server, monkeypatch):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)
    client = TestClient(server.app)

    assert client.get("/.well-known/glama.json").status_code == 404
    login = client.get("/oauth/authorize", params=_authorize_params(server))
    signup = client.get("/oauth/authorize", params=_authorize_params(server, auth_mode="signup"))
    root = client.get("/")
    metadata = client.get("/.well-known/oauth-authorization-server")
    for resp in (login, signup, root, metadata):
        text = resp.text + json.dumps(dict(resp.headers))
        assert "sleepwalker.ai" not in text
        assert "onrender" not in text
    for page in (login.text, signup.text):
        lowered = page.lower()
        assert "terms" not in lowered
        assert "privacy" not in lowered
        assert "pricing" not in lowered
        assert "prepaid" not in lowered
        assert '<img src="/favicon.svg"' in page


# Defaults --------------------------------------------------------------------


def test_defaults_are_local_and_oauth_stays_off(reload_server):
    module = reload_server(
        MCP_PUBLIC_BASE_URL=None,
        MCP_RESOURCE_URL=None,
        MCP_OAUTH_ISSUER_URL=None,
        MCP_OAUTH_CLIENT_ID=None,
        MCP_OAUTH_CLIENT_SECRET=None,
        MCP_OAUTH_REDIRECT_URIS=None,
        MCP_OAUTH_CIMD_ALLOWED_HOSTS=None,
        MCP_OAUTH_ALLOW_CIMD_CLIENTS=None,
        MCP_ALLOWED_HOSTS=None,
        MCP_ALLOWED_ORIGINS=None,
        MCP_ENABLE_WRITE_TOOLS=None,
    )

    assert module.ENGINE_INTERNAL_BASE_URL == "http://localhost:8000"
    assert module.MCP_PUBLIC_BASE_URL == "http://localhost:8002"
    assert module.MCP_RESOURCE_URL == "http://localhost:8002/mcp"
    assert module.MCP_OAUTH_CLIENT_ID == "sleepwalker-local"
    assert module.MCP_OAUTH_CLIENT_SECRET == ""
    assert module.MCP_OAUTH_REDIRECT_URIS == []
    assert module._cimd_allowed_hosts() == []
    assert module._cimd_clients_enabled() is False
    assert module.MCP_ENABLE_WRITE_TOOLS is True
    assert module.MCP_ALLOWED_HOSTS == ["localhost:*", "127.0.0.1:*"]
    assert module.MCP_ALLOWED_ORIGINS == ["http://localhost:*", "http://127.0.0.1:*"]

    resp = TestClient(module.app).get("/oauth/authorize", params=_authorize_params(module))
    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_redirect_uri"


def test_client_metadata_documents_need_configured_hosts(reload_server, monkeypatch):
    module = reload_server(MCP_OAUTH_ALLOW_CIMD_CLIENTS="true", MCP_OAUTH_CIMD_ALLOWED_HOSTS=None)
    monkeypatch.setattr(
        module,
        "_download_cimd_metadata",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("metadata fetched")),
    )

    resp = TestClient(module.app).get(
        "/oauth/authorize",
        params=_authorize_params(module, client_id=CIMD_CLIENT_ID),
    )

    assert resp.status_code == 400
    assert resp.json()["error"] == "invalid_client"


def test_client_metadata_redirect_list_never_falls_back_to_server_list(server):
    assert server._redirect_uri_allowed(CLAUDE_REDIRECT_URI) is True
    assert server._redirect_uri_allowed(CLAUDE_REDIRECT_URI, []) is False


# Sign-up from the login page ------------------------------------------------


def _signup_form(server, verifier):
    return {
        **_authorize_params(server, verifier),
        "intent": "signup_start",
        "email": "new-user@example.com",
        "password": "correct horse battery staple",
    }


@pytest.fixture
def supabase_auth(server, monkeypatch):
    monkeypatch.setattr(server, "SUPABASE_URL", "http://127.0.0.1:54321")
    monkeypatch.setattr(server, "SUPABASE_ANON_KEY", "local-anon-key")
    # Sign-up from the sign-in page is off unless MCP_OAUTH_ALLOW_SIGNUP is set.
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)


def test_signup_with_email_confirmation_off_continues_authorization(server, supabase_auth, monkeypatch):
    fake_db = _FakeMcpClient(profiles=[{"id": "user-new", "suspended_at": None}])
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)
    auth_calls = []

    def fake_post(url, **kwargs):
        auth_calls.append(url.rsplit("/", 1)[-1])
        assert url.endswith("/auth/v1/signup")
        # Confirmation off: Supabase confirms the account and returns a session.
        return _FakeHttpResponse({
            "access_token": "supabase-session-access-token",
            "token_type": "bearer",
            "refresh_token": "supabase-session-refresh-token",
            "user": {"id": "user-new", "email": "new-user@example.com", "identities": [{"id": "identity-1"}]},
        })

    monkeypatch.setattr(server.requests, "post", fake_post)
    client = TestClient(server.app)
    verifier = "v" * 64

    resp = client.post("/oauth/authorize", data=_signup_form(server, verifier), follow_redirects=False)

    assert resp.status_code == 302, resp.text
    redirect = urlparse(resp.headers["location"])
    params = parse_qs(redirect.query)
    assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == CLAUDE_REDIRECT_URI
    assert params["state"] == ["state-1"]
    assert auth_calls == ["signup"]

    token = client.post("/oauth/token", data=_token_form(server, params["code"][0], verifier))
    assert token.status_code == 200, token.text
    issued = fake_db.mcp_tokens[-1]
    assert issued["user_id"] == "user-new"
    assert issued["name"] == "Connected app (new-user@example.com)"
    stored = json.dumps([fake_db.mcp_tokens, fake_db.oauth_codes])
    assert "supabase-session" not in stored
    assert "supabase-session" not in token.text


def test_signup_with_email_confirmation_on_asks_for_the_code(server, supabase_auth, monkeypatch):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)

    def fake_post(url, **_kwargs):
        assert url.endswith("/auth/v1/signup")
        # Confirmation on: Supabase returns the unconfirmed user object itself.
        return _FakeHttpResponse({
            "id": "pending-user",
            "email": "new-user@example.com",
            "identities": [{"id": "identity-1"}],
            "confirmation_sent_at": "2026-11-17T00:00:00Z",
        })

    monkeypatch.setattr(server.requests, "post", fake_post)

    resp = TestClient(server.app).post("/oauth/authorize", data=_signup_form(server, "v" * 64))

    assert resp.status_code == 200
    assert 'id="authorize-title">Check your email</h1>' in resp.text
    assert 'name="intent" value="signup_verify"' in resp.text
    assert fake_db.oauth_codes == []


@pytest.mark.parametrize(
    "body",
    [
        {"id": "obfuscated-user", "email": "new-user@example.com", "identities": []},
        {"user": {"id": "obfuscated-user", "email": "new-user@example.com", "identities": []}},
    ],
)
def test_signup_for_an_existing_address_is_refused(server, supabase_auth, monkeypatch, body):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "_get_supabase_client", lambda: fake_db)
    monkeypatch.setattr(server.requests, "post", lambda url, **_kwargs: _FakeHttpResponse(body))

    resp = TestClient(server.app).post("/oauth/authorize", data=_signup_form(server, "v" * 64))

    assert resp.status_code == 200
    assert "We could not create that account" in resp.text
    assert fake_db.oauth_codes == []
