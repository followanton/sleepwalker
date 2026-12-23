"""Security hardening of the MCP server.

Covers startup checks, constant-time comparisons, OAuth client binding, bounded
audit rows, ID validation before engine calls, how the engine is called, what
clients are told when the database is away, blocking work kept off the event loop,
page security headers and local defaults.
"""

import asyncio
import base64
import hashlib
import importlib
import json
import os
import re
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

import api_security
import database
import mcp_tools
from mcp_security import (
    AUDIT_METADATA_MAX_BYTES,
    AUDIT_METADATA_MAX_STRING_CHARS,
    McpTokenRecord,
    sanitize_audit_metadata,
)
from secret_policy import WeakSecretError
from tests.test_mcp_server import _database_with_token, _FakeMcpClient, _pkce_challenge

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
    # These counts live in module memory; every test starts empty.
    monkeypatch.setattr(mcp_server_cloud, "_oauth_approval_attempts", {})
    monkeypatch.setattr(api_security, "_rejection_audited_at", {})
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


def _issue_code(server, monkeypatch, client, verifier, **token):
    """Approve the app with an MCP token; returns the code and the fake database."""

    raw_token, fake_db = _database_with_token(**token)
    monkeypatch.setattr(server, "get_database", lambda: fake_db)
    resp = client.post(
        "/oauth/authorize",
        data={**_authorize_params(server, verifier), "mcp_token": raw_token},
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


def test_mcp_server_refuses_to_start_without_a_database(server, monkeypatch):
    monkeypatch.setattr(database, "_database", None)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(database.DatabaseConfigError, match="DATABASE_URL is not set"):
        with TestClient(server.app):
            pass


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


@pytest.mark.parametrize(
    "overrides",
    [
        {"redirect_uri": "https://claude.ai/another/callback"},
        {"redirect_uri": None},
        {"resource": "https://another-server.example/mcp"},
    ],
    ids=["another redirect", "no redirect", "another server"],
)
def test_a_code_is_bound_to_its_redirect_and_server(server, monkeypatch, overrides):
    client = TestClient(server.app)
    verifier = "v" * 64
    code, fake_db = _issue_code(server, monkeypatch, client, verifier)

    # The failed try uses the code up, so nobody can go on trying with it.
    for form in (_token_form(server, code, verifier, **overrides), _token_form(server, code, verifier)):
        resp = client.post("/oauth/token", data=form)
        assert (resp.status_code, resp.json()) == (400, {"error": "invalid_grant"})
    assert len(fake_db.mcp_tokens) == 1


@pytest.mark.parametrize("store", ["database", "memory"])
def test_a_code_works_once_and_not_for_long(server, monkeypatch, store):
    monkeypatch.setattr(server, "MCP_OAUTH_CODE_STORE", store)
    client = TestClient(server.app)
    verifier = "v" * 64

    code, fake_db = _issue_code(server, monkeypatch, client, verifier)
    assert len(fake_db.oauth_codes) == (1 if store == "database" else 0)
    statuses = [client.post("/oauth/token", data=_token_form(server, code, verifier)).status_code for _ in range(2)]
    assert statuses == [200, 400]

    monkeypatch.setattr(server, "MCP_OAUTH_CODE_TTL_SECONDS", -1)
    expired, fake_db = _issue_code(server, monkeypatch, client, verifier)
    resp = client.post("/oauth/token", data=_token_form(server, expired, verifier))
    assert (resp.status_code, resp.json()) == (400, {"error": "invalid_grant"})
    assert len(fake_db.mcp_tokens) == 1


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
    monkeypatch.setattr(server, "get_database", lambda: fake_db)
    monkeypatch.setattr(server, "_call_engine_internal", lambda path, payload: {"ok": True})

    async def call():
        server._current_mcp_token.set(_token_ctx(server))
        return await mcp_tools.suggest_sleepwalker_visibility_prompts(
            url="https://example.com/" + "p" * 50_000,
            brand_name="B" * 50_000,
        )

    assert asyncio.run(call()) == {"text_notice": mcp_tools.OUTSIDE_TEXT_NOTICE, "ok": True}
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
    monkeypatch.setattr(server, "get_database", lambda: fake_db)

    resp = TestClient(server.app).post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers=headers,
    )

    assert resp.status_code == 401
    assert fake_db.audit_events == []


def test_repeated_rejections_write_one_audit_row_a_minute(server, monkeypatch):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "get_database", lambda: fake_db)
    monkeypatch.setattr(server, "_call_engine_internal", lambda path, payload: {"tests": []})
    monkeypatch.setattr(server, "MCP_RATE_LIMIT_PER_HOUR", 1)

    async def list_tests():
        server._current_mcp_token.set(_token_ctx(server))
        return await mcp_tools.list_sleepwalker_tests()

    def rejected_calls(count):
        for _ in range(count):
            with pytest.raises(server.McpRateLimitError):
                asyncio.run(list_tests())
        return [row["error_code"] for row in fake_db.audit_events if not row["success"]]

    assert asyncio.run(list_tests()) == {"tests": []}
    # A client that keeps calling cannot fill the database with refusals.
    assert rejected_calls(5) == ["McpRateLimitError"]
    api_security._rejection_audited_at["token-1", "McpRateLimitError"] -= 61
    assert rejected_calls(5) == ["McpRateLimitError"] * 2


def test_calls_without_the_needed_access_are_written_down_once_a_minute(server, monkeypatch):
    fake_db = _FakeMcpClient()
    monkeypatch.setattr(server, "get_database", lambda: fake_db)
    monkeypatch.setattr(server, "_call_engine_internal", lambda path, payload: {"tests": []})
    monkeypatch.setattr(server, "MCP_RATE_LIMIT_PER_HOUR", 1)

    async def call(tool, **arguments):
        server._current_mcp_token.set(replace(_token_ctx(server), scopes=("tests:read",)))
        return await getattr(mcp_tools, tool)(**arguments)

    for _ in range(5):
        with pytest.raises(server.McpScopeError):
            asyncio.run(call("delete_sleepwalker_test", test_id=RUN_ID))
    assert [row["error_code"] for row in fake_db.audit_events] == ["McpScopeError"]
    # They do not count, so the token can still do what it may do.
    assert asyncio.run(call("list_sleepwalker_tests")) == {"tests": []}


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
        ("update_sleepwalker_test", {"test_id": f"{RUN_ID}/delete#", "name": "New name"}),
        ("delete_sleepwalker_test", {"test_id": f"../runs/{RUN_ID}"}),
        ("list_sleepwalker_tests", {"starting_after": "nope"}),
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
    asyncio.run(mcp_tools.delete_sleepwalker_test(test_id=f" {RUN_ID} "))

    assert engine_calls == [
        f"/v1/internal/mcp/runs/by-id/{RUN_ID}",
        f"/v1/internal/mcp/visibility/runs/{RUN_ID}/cancel",
        f"/v1/internal/mcp/tests/{RUN_ID}/delete",
    ]


# Calls to the engine --------------------------------------------------------


@pytest.fixture
def engine(server, monkeypatch):
    """A loopback engine: it keeps the requests it gets and gives the answer the test sets."""

    stub = SimpleNamespace(requests=[], status=200, headers={}, body=b'{"ok": true}')

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            headers = {name.lower(): value for name, value in self.headers.items()}
            stub.requests.append((self.path, headers, json.loads(body)))
            self.send_response(stub.status)
            for name, value in {**stub.headers, "Content-Length": str(len(stub.body))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(stub.body)

        def do_GET(self):
            stub.requests.append((self.path, {}, None))
            self.send_error(500)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
        stub.url = f"http://127.0.0.1:{httpd.server_port}"
        monkeypatch.setattr(server, "ENGINE_INTERNAL_BASE_URL", stub.url)
        yield stub
        httpd.shutdown()


def test_engine_calls_go_straight_to_the_engine(server, engine, monkeypatch, tmp_path):
    netrc = tmp_path / "netrc"
    netrc.write_text("machine 127.0.0.1 login someone password from-netrc\n")
    monkeypatch.setenv("NETRC", str(netrc))
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        # Nothing listens there: a call through this proxy would fail.
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)

    assert server._call_engine_internal("/v1/internal/mcp/tests/list", {"user_id": "user-1"}) == {"ok": True}

    [(path, headers, payload)] = engine.requests
    assert (path, payload) == ("/v1/internal/mcp/tests/list", {"user_id": "user-1"})
    assert headers["x-internal-mcp-secret"] == server.ENGINE_INTERNAL_MCP_SECRET
    assert "authorization" not in headers


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_engine_redirects_are_errors_and_never_followed(server, engine, status):
    engine.status, engine.body = status, b""
    engine.headers = {"Location": f"{engine.url}/elsewhere"}

    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        server._call_engine_internal("/v1/internal/mcp/tests/list", {"user_id": "user-1"})

    assert [path for path, _headers, _payload in engine.requests] == ["/v1/internal/mcp/tests/list"]


@pytest.mark.parametrize(
    "status,body,message",
    [
        (404, b'{"detail": "Saved test not found"}', "Saved test not found"),
        # The reason and the field a client needs to correct its call arrive as JSON text.
        (
            400,
            '{"detail": {"reason": "invalid_test", "field": "platforms", "message": "T\u00e4hele"}}'.encode(),
            '{"reason": "invalid_test", "field": "platforms", "message": "T\u00e4hele"}',
        ),
        # A wrong value arrives as one sentence, without the value itself.
        (
            422,
            b'{"detail": [{"type": "country_code", "loc": ["body", "country"], "msg": "use a two-letter code", "input": "USA"}]}',
            "Invalid request: country: use a two-letter code",
        ),
        (502, b"Bad gateway", "Bad gateway"),
        (500, b"", "Engine delegation failed with HTTP 500"),
        (500, b'{"error": "no detail"}', "Engine delegation failed with HTTP 500"),
        (200, b"not json", "Engine delegation returned invalid JSON"),
        (200, b"[]", "Engine delegation returned unexpected payload"),
    ],
)
def test_engine_errors_keep_their_details(server, engine, status, body, message):
    engine.status, engine.body = status, body

    with pytest.raises(RuntimeError) as excinfo:
        server._call_engine_internal("/v1/internal/mcp/tests/list", {})

    assert str(excinfo.value) == message


def test_an_unreachable_engine_is_reported_without_its_address(server, monkeypatch):
    monkeypatch.setattr(server, "ENGINE_INTERNAL_BASE_URL", "http://127.0.0.1:9")

    with pytest.raises(RuntimeError) as excinfo:
        server._call_engine_internal("/v1/internal/mcp/tests/list", {})

    assert str(excinfo.value) == "Engine delegation request failed"


# The database is away ---------------------------------------------------------


class _DatabaseWithFaults(_FakeMcpClient):
    """The fake database, but using one of its tables fails."""

    def __init__(self, good, table, fault):
        self.tables, self._table, self._fault = good.tables, table, fault

    def table(self, name):
        if name == self._table:
            raise self._fault
        return super().table(name)


_OUTAGES = [
    database.DatabaseUnavailable("connection to server at 10.1.2.3 failed"),
    PoolTimeout("couldn't get a connection after 10.00 sec"),
]


@pytest.mark.parametrize("fault", _OUTAGES, ids=["connection lost", "no free connection"])
@pytest.mark.parametrize("table", ["mcp_tokens", "profiles"])
def test_a_database_outage_is_not_reported_as_a_bad_token(server, monkeypatch, table, fault):
    raw_token, good = _database_with_token()
    monkeypatch.setattr(server, "get_database", lambda: _DatabaseWithFaults(good, table, fault))

    resp = TestClient(server.app).post("/mcp", json={}, headers={"Authorization": f"Bearer {raw_token}"})

    assert resp.status_code == 503
    assert resp.json() == {"error": "The database is not available. Try again in a moment."}
    # This header would make a client drop its token and ask for a new approval.
    assert "www-authenticate" not in resp.headers


def test_an_unexpected_fault_is_not_reported_as_a_bad_token(server, monkeypatch):
    raw_token, good = _database_with_token()
    fault = RuntimeError("internal detail")
    monkeypatch.setattr(server, "get_database", lambda: _DatabaseWithFaults(good, "mcp_tokens", fault))

    resp = TestClient(server.app).post("/mcp", json={}, headers={"Authorization": f"Bearer {raw_token}"})

    assert resp.status_code == 500
    assert resp.json() == {"error": "MCP authentication failed"}
    assert "www-authenticate" not in resp.headers


def test_a_code_survives_a_database_outage_at_the_token_endpoint(server, monkeypatch):
    client = TestClient(server.app)
    verifier = "v" * 64
    code, good = _issue_code(server, monkeypatch, client, verifier)
    away = _DatabaseWithFaults(good, "mcp_oauth_authorization_codes", _OUTAGES[0])
    monkeypatch.setattr(server, "get_database", lambda: away)

    refused = client.post("/oauth/token", data=_token_form(server, code, verifier))
    assert (refused.status_code, refused.json()) == (503, {"error": "temporarily_unavailable"})
    assert refused.headers["cache-control"] == "no-store"

    monkeypatch.setattr(server, "get_database", lambda: good)
    assert client.post("/oauth/token", data=_token_form(server, code, verifier)).status_code == 200


@pytest.mark.parametrize(
    "fault,status,error",
    [(_OUTAGES[0], 503, "temporarily_unavailable"), (RuntimeError("internal detail"), 500, "server_error")],
)
def test_token_endpoint_faults_name_no_internals(server, monkeypatch, fault, status, error):
    client = TestClient(server.app)
    verifier = "v" * 64
    code, good = _issue_code(server, monkeypatch, client, verifier)
    monkeypatch.setattr(server, "get_database", lambda: _DatabaseWithFaults(good, "mcp_tokens", fault))

    resp = client.post("/oauth/token", data=_token_form(server, code, verifier))

    assert (resp.status_code, resp.json()) == (status, {"error": error})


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

    monkeypatch.setattr(server, "get_database", get_client)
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

    monkeypatch.setattr(server, "get_database", lambda: _FakeMcpClient())
    monkeypatch.setattr(server, "validate_mcp_token", validate)
    token = "sw_mcp_live_" + "y" * 40

    resp = TestClient(server.app).post("/mcp", json={}, headers={"Authorization": f"Bearer {token}"})

    assert resp.status_code == 401
    assert calls == [token]


def test_oauth_approval_and_token_exchange_run_off_the_event_loop(server, monkeypatch):
    raw_token, fake_db = _database_with_token()
    verifier = "v" * 64
    lookups = []

    def get_client():
        _assert_off_event_loop()
        lookups.append("database")
        return fake_db

    monkeypatch.setattr(server, "get_database", get_client)
    client = TestClient(server.app)

    approved = client.post(
        "/oauth/authorize",
        data={**_authorize_params(server, verifier), "mcp_token": raw_token},
        follow_redirects=False,
    )
    assert approved.status_code == 302
    code = parse_qs(urlparse(approved.headers["location"]).query)["code"][0]
    assert client.post("/oauth/token", data=_token_form(server, code, verifier)).status_code == 200
    assert lookups == ["database", "database"]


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


def test_approval_page_sends_strict_security_headers(server):
    resp = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server))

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


def test_pages_link_no_hosted_service_and_glama_claim_is_gone(server):
    client = TestClient(server.app)

    assert client.get("/.well-known/glama.json").status_code == 404
    approval = client.get("/oauth/authorize", params=_authorize_params(server))
    root = client.get("/")
    root_page = client.get("/", headers={"Accept": "text/html"})
    metadata = client.get("/.well-known/oauth-authorization-server")
    for resp in (approval, root, root_page, metadata):
        text = resp.text + json.dumps(dict(resp.headers))
        assert "sleepwalker.ai" not in text
        assert "onrender" not in text
    lowered = approval.text.lower()
    for word in ("terms", "privacy", "pricing", "prepaid", "sign up", "sign in", "email"):
        assert word not in lowered
    assert '<img src="/favicon.svg"' in approval.text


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
