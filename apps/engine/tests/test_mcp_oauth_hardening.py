"""Hardening of the MCP OAuth approval page and client metadata documents.

- An app is approved by pasting an MCP token of this server. The token is never
  shown again, kept or logged, and the app gets no more access than it has.
- Approval attempts are limited per client address.
- Per-client limits key on the direct client address, never on forwarded
  headers a client can set itself.
- Client ID metadata documents are fetched over real TLS on port 443 only,
  from public addresses, without proxies, .netrc, redirects or unbounded time.

Network tests use a loopback TLS server for claude.ai and a synthetic public
address. Nothing reaches the internet.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from database import DatabaseUnavailable
from mcp_security import MCP_APP_TOKEN_PREFIX, MCP_TOKEN_PREFIX, hash_mcp_token
from tests.test_mcp_server import _database_with_token
from tests.test_mcp_server_security import (
    CIMD_CLIENT_ID,
    CLAUDE_REDIRECT_URI,
    STRONG_CLIENT_SECRET,
    _assert_html_security_headers,
    _authorize_params,
    _token_form,
)

PUBLIC_IP = "93.184.216.34"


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
    """The MCP server with one configured OAuth client and empty attempt counts."""

    import mcp_server_cloud

    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_REDIRECT_URIS", [CLAUDE_REDIRECT_URI])
    monkeypatch.setattr(mcp_server_cloud, "MCP_OAUTH_CLIENT_SECRET", STRONG_CLIENT_SECRET)
    monkeypatch.setattr(mcp_server_cloud, "_oauth_authorization_codes", {})
    monkeypatch.setattr(mcp_server_cloud, "_oauth_approval_attempts", {})
    return mcp_server_cloud


def _metadata_document(client_id: str = CIMD_CLIENT_ID) -> dict:
    return {
        "client_id": client_id,
        "redirect_uris": [CLAUDE_REDIRECT_URI],
        "response_types": ["code"],
        "grant_types": ["authorization_code"],
        "token_endpoint_auth_method": "none",
    }


@pytest.fixture
def cimd_enabled(server, monkeypatch):
    monkeypatch.setenv("MCP_OAUTH_ALLOW_CIMD_CLIENTS", "true")
    monkeypatch.setenv("MCP_OAUTH_CIMD_ALLOWED_HOSTS", "claude.ai")
    monkeypatch.setattr(server, "_oauth_cimd_preauth_hits", {})
    return server


# Approval with an MCP token ------------------------------------------------------


@pytest.fixture
def approve(server, monkeypatch):
    """approve(raw_token, fake_db, ...) posts the approval page like a browser does."""

    client = TestClient(server.app)

    def submit(raw_token, fake_db=None, *, headers=None, **params):
        if fake_db is not None:
            monkeypatch.setattr(server, "get_database", lambda: fake_db)
        return client.post(
            "/oauth/authorize",
            data={**_authorize_params(server, "v" * 64, **params), "mcp_token": raw_token},
            headers=headers or {},
            follow_redirects=False,
        )

    return submit


def _code(resp) -> str:
    assert resp.status_code == 302, resp.text
    return parse_qs(urlparse(resp.headers["location"]).query)["code"][0]


def _assert_refused(resp, status, message, pasted):
    """The approval page again, with the reason and an empty field."""

    assert resp.status_code == status
    assert f'role="alert">{message}</p>' in resp.text
    assert 'name="mcp_token"' in resp.text
    assert "location" not in resp.headers
    if pasted.strip():
        assert pasted.strip() not in resp.text
    _assert_html_security_headers(resp)


INVALID = "That token is not valid. It may be mistyped, revoked or expired."


def test_a_pasted_token_approves_the_app_and_is_kept_nowhere(server, approve, caplog):
    caplog.set_level(logging.DEBUG)
    raw_token, fake_db = _database_with_token(name="Laptop", user_id="user-7")

    # Whitespace around a pasted token does not matter.
    resp = approve(f"  {raw_token}\n", fake_db)

    code = _code(resp)
    redirect = urlparse(resp.headers["location"])
    assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == CLAUDE_REDIRECT_URI
    assert parse_qs(redirect.query) == {"code": [code], "state": ["state-1"]}

    issued = TestClient(server.app).post("/oauth/token", data=_token_form(server, code, "v" * 64)).json()
    # The app has a token of its own, for the account of the token that approved it.
    app_token = issued["access_token"]
    assert app_token.startswith(MCP_APP_TOKEN_PREFIX) and app_token != raw_token
    row = fake_db.mcp_tokens[-1]
    assert (row["token_hash"], row["user_id"], row["name"]) == (hash_mcp_token(app_token), "user-7", "Connected app (Laptop)")

    assert issued["expires_in"] == 30 * 24 * 60 * 60
    assert timedelta(days=29) < datetime.fromisoformat(row["expires_at"]) - datetime.now(UTC) <= timedelta(days=30)

    kept = json.dumps(fake_db.tables, default=str)
    for secret in (raw_token, app_token, code):
        assert secret not in kept
    assert raw_token not in resp.text + resp.headers["location"]
    assert raw_token not in caplog.text and app_token not in caplog.text


@pytest.mark.parametrize(
    "pasted",
    [
        "hunter2-not-a-token",
        "sw_mcp_live_short",
        "sw_mcp_live_" + "x" * 43,
        "sw_api_live_" + "x" * 43,
        "Bearer sw_mcp_live_" + "x" * 43,
        "sw_mcp_live_" + "\u00e4" * 43,
        "sw_mcp_live_" + "x" * 20_000,
    ],
    ids=["text", "too short", "unknown", "API key", "header", "not ASCII", "too long"],
)
def test_text_that_is_not_a_known_token_is_refused(approve, caplog, pasted):
    caplog.set_level(logging.DEBUG)
    _raw_token, fake_db = _database_with_token()

    _assert_refused(approve(pasted, fake_db), 401, INVALID, pasted)

    assert fake_db.oauth_codes == []
    assert pasted not in caplog.text


@pytest.mark.parametrize("pasted", ["", "   "])
def test_an_empty_field_asks_for_a_token(approve, pasted):
    _raw_token, fake_db = _database_with_token()

    _assert_refused(approve(pasted, fake_db), 400, "Paste your MCP token.", pasted)

    assert fake_db.oauth_codes == []


@pytest.mark.parametrize(
    "token,status,message",
    [
        ({"status": "revoked"}, 401, INVALID),
        ({"revoked_at": "2026-01-01T00:00:00+00:00"}, 401, INVALID),
        ({"expires_at": "2026-01-01T00:00:00+00:00"}, 401, INVALID),
        ({"suspended_at": "2026-01-01T00:00:00+00:00"}, 403, "This account is suspended."),
        (
            {"scopes": ["pages:content:serialize"]},
            403,
            "That token does not include the access this app asks for. Use another token.",
        ),
    ],
    ids=["revoked", "has a revocation date", "expired", "suspended account", "no scope in common"],
)
def test_a_known_token_that_may_not_approve_is_refused(approve, caplog, token, status, message):
    caplog.set_level(logging.DEBUG)
    raw_token, fake_db = _database_with_token(**token)

    _assert_refused(approve(raw_token, fake_db), status, message, raw_token)

    assert fake_db.oauth_codes == []
    assert raw_token not in caplog.text


ACCESS_LINES = {
    "view tests": "View saved <strong>Content Intelligence</strong> and <strong>AI Visibility</strong> tests.",
    "view results": "Read reports, citations, prompt responses, and recommendations.",
    "runs": "Run page analysis, prompt suggestions, AI Visibility, and Content Intelligence actions.",
    "saved tests": "Create, change and delete saved tests, also ones that run on a schedule.",
    "cost": "Use credits and your AI provider keys when actions run.",
    "read only": "This connection cannot create runs, spend credits, or change saved tests.",
}


@pytest.mark.parametrize(
    "requested,shown",
    [
        ("tests:read runs:read", {"view tests", "view results", "read only"}),
        ("tests:read tests:write", {"view tests", "saved tests", "cost"}),
        ("runs:read visibility:runs:create", {"view results", "runs", "cost"}),
        ("tests:write content_intelligence:content:score", {"runs", "saved tests", "cost"}),
    ],
)
def test_the_page_names_the_access_an_app_asks_for(server, requested, shown):
    page = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server, scope=requested)).text

    assert {name for name, line in ACCESS_LINES.items() if line in page} == shown


@pytest.mark.parametrize(
    "token_scopes,requested,granted",
    [
        (["tests:read"], "tests:read runs:read", ["tests:read"]),
        (["runs:read", "tests:read"], "tests:read tests:write visibility:runs:create", ["tests:read"]),
        (["tests:read", "tests:write"], "tests:read tests:write visibility:runs:create", ["tests:read", "tests:write"]),
        (["tests:read", "visibility:runs:create"], "tests:read tests:write visibility:runs:create", ["tests:read", "visibility:runs:create"]),
        # A stronger token does not give the app more than it asked for.
        (["runs:read", "tests:read", "tests:write"], "tests:read", ["tests:read"]),
    ],
)
def test_an_app_gets_only_the_access_it_asks_for_and_the_token_has(server, approve, token_scopes, requested, granted):
    raw_token, fake_db = _database_with_token(scopes=token_scopes)

    code = _code(approve(raw_token, fake_db, scope=requested))
    issued = TestClient(server.app).post("/oauth/token", data=_token_form(server, code, "v" * 64)).json()

    assert issued["scope"].split() == granted
    assert fake_db.mcp_tokens[-1]["scopes"] == granted


def test_the_access_of_an_app_ends_with_the_token_that_approved_it(server, approve):
    ends = datetime.now(UTC) + timedelta(days=2)
    raw_token, fake_db = _database_with_token(expires_at=ends.isoformat())

    code = _code(approve(raw_token, fake_db))
    issued = TestClient(server.app).post("/oauth/token", data=_token_form(server, code, "v" * 64)).json()

    row = fake_db.mcp_tokens[-1]
    assert (row["approved_by"], datetime.fromisoformat(row["expires_at"])) == ("token-1", ends)
    assert timedelta(days=2, minutes=-1) < timedelta(seconds=issued["expires_in"]) <= timedelta(days=2)


@pytest.mark.parametrize(
    "change", [{"status": "revoked"}, {"revoked_at": "2026-01-01T00:00:00+00:00"}, {"expires_at": "2026-01-01T00:00:00+00:00"}, None]
)
def test_a_token_that_ended_meanwhile_gives_the_app_no_access(server, approve, change):
    raw_token, fake_db = _database_with_token()
    code = _code(approve(raw_token, fake_db))
    if change:
        fake_db.mcp_tokens[0].update(change)
    else:
        fake_db.mcp_tokens.clear()
    known = len(fake_db.mcp_tokens)

    resp = TestClient(server.app).post("/oauth/token", data=_token_form(server, code, "v" * 64))

    assert (resp.status_code, resp.json()) == (400, {"error": "invalid_grant"})
    assert len(fake_db.mcp_tokens) == known


def test_the_token_of_an_app_cannot_approve_another_app(server, approve):
    raw_token, fake_db = _database_with_token()
    code = _code(approve(raw_token, fake_db))
    app_token = TestClient(server.app).post("/oauth/token", data=_token_form(server, code, "v" * 64)).json()["access_token"]

    # It works for the app itself.
    assert server._authenticate_mcp_token_blocking(app_token).user_id == "user-1"
    # But an app cannot use it to get itself a new one when it runs out.
    _assert_refused(
        approve(app_token),
        403,
        "That token belongs to an app, and an app cannot approve another one. Use a token made with manage.py.",
        app_token,
    )
    assert len(fake_db.oauth_codes) == 1

    # Without the mark it is a different token, which nobody issued.
    unmarked = MCP_TOKEN_PREFIX + app_token.removeprefix(MCP_APP_TOKEN_PREFIX)
    _assert_refused(approve(unmarked), 401, INVALID, unmarked)


def test_a_token_in_the_page_address_is_not_repeated_on_the_page(server):
    raw_token, _fake_db = _database_with_token()

    resp = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server, mcp_token=raw_token))

    assert resp.status_code == 200
    assert raw_token not in resp.text


@pytest.mark.parametrize("table", ["mcp_tokens", "profiles", "mcp_oauth_authorization_codes"])
def test_a_database_outage_keeps_the_approval_page_open(server, approve, monkeypatch, table):
    raw_token, fake_db = _database_with_token()
    working = fake_db.table

    def table_or_outage(name):
        if name == table:
            raise DatabaseUnavailable("connection to server at 10.1.2.3 failed")
        return working(name)

    monkeypatch.setattr(fake_db, "table", table_or_outage)
    resp = approve(raw_token, fake_db)

    _assert_refused(resp, 503, "The database is not available. Try again in a moment.", raw_token)
    assert "10.1.2.3" not in resp.text


# Attempts per client address ------------------------------------------------------


@pytest.fixture
def limits(server, monkeypatch):
    """Adjustable attempt limits."""

    def set_limits(per_address=30, window=900):
        monkeypatch.setattr(server, "MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS", per_address)
        monkeypatch.setattr(server, "MCP_OAUTH_LOGIN_WINDOW_SECONDS", window)

    set_limits()
    return set_limits


def test_attempt_limit_settings_have_safe_defaults(reload_server):
    names = ("MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS", "MCP_OAUTH_LOGIN_WINDOW_SECONDS")

    def settings(attempts, window):
        module = reload_server(**dict(zip(names, (attempts, window))))
        return tuple(getattr(module, name) for name in names)

    assert settings(None, None) == (30, 900)
    # An empty value means the default, like the other settings.
    assert settings("", "") == (30, 900)
    assert settings("0", "60") == (0, 60)
    # A window of no length would let every attempt through.
    assert settings("5", "0") == (5, 1)


def test_attempts_from_one_address_are_limited_whatever_it_claims_to_forward(server, approve, limits):
    limits(per_address=3)
    raw_token, fake_db = _database_with_token()

    for n in range(3):
        guess = f"sw_mcp_live_{n}" + "x" * 42
        _assert_refused(approve(guess, fake_db, headers={"x-forwarded-for": f"203.0.113.{n}"}), 401, INVALID, guess)

    # Now even the right token has to wait, and it is not looked up any more.
    fake_db.tables["mcp_tokens"][0]["last_used_at"] = None
    spoofed = {"x-forwarded-for": "198.51.100.1", "cf-connecting-ip": "198.51.100.2"}
    _assert_refused(
        approve(raw_token, headers=spoofed),
        429,
        "Too many attempts. Wait a few minutes and try again.",
        raw_token,
    )
    assert fake_db.tables["mcp_tokens"][0]["last_used_at"] is None
    assert list(server._oauth_approval_attempts) == ["testclient"]


def test_attempts_outside_the_window_no_longer_count(server, approve, limits):
    limits(per_address=2, window=60)
    raw_token, fake_db = _database_with_token()
    now = time.monotonic()
    server._oauth_approval_attempts["testclient"] = [now - 61] * 5

    assert approve(raw_token, fake_db).status_code == 302
    assert approve(raw_token).status_code == 302
    assert approve(raw_token).status_code == 429
    # The attempts that ran out are forgotten, and a refused one adds nothing.
    assert len(server._oauth_approval_attempts["testclient"]) == 2


def test_a_limit_of_zero_is_off(server, approve, limits):
    limits(per_address=0)
    _raw_token, fake_db = _database_with_token()

    assert {approve("wrong", fake_db).status_code for _ in range(35)} == {401}
    assert server._oauth_approval_attempts == {}


def test_concurrent_attempts_cannot_pass_the_limit(server, limits):
    limits(per_address=5)
    barrier = threading.Barrier(20)
    outcomes = []

    def attempt():
        barrier.wait()
        try:
            server._count_approval_attempt("192.0.2.1")
            outcomes.append("counted")
        except server.McpAuthError as exc:
            outcomes.append((exc.message, exc.status_code))

    threads = [threading.Thread(target=attempt) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert outcomes.count("counted") == 5
    assert outcomes.count(("too_many_attempts", 429)) == 15


def test_the_attempt_table_stays_bounded(server, monkeypatch, limits):
    limits(per_address=2)
    monkeypatch.setattr(server, "_OAUTH_APPROVAL_MAX_TRACKED_ADDRESSES", 20)

    for n in range(200):
        server._count_approval_attempt(f"192.0.2.{n}")
        assert len(server._oauth_approval_attempts) <= 20

    # The newest addresses are kept, with their counts.
    server._count_approval_attempt("192.0.2.199")
    with pytest.raises(server.McpAuthError, match="too_many_attempts"):
        server._count_approval_attempt("192.0.2.199")


def test_expired_addresses_make_room_before_recent_ones(server, monkeypatch, limits):
    limits(per_address=2, window=60)
    monkeypatch.setattr(server, "_OAUTH_APPROVAL_MAX_TRACKED_ADDRESSES", 20)
    now = time.monotonic()
    server._oauth_approval_attempts.update({f"192.0.2.{n}": [now] for n in range(10)})
    server._oauth_approval_attempts.update({f"198.51.100.{n}": [now - 61] for n in range(10)})

    server._count_approval_attempt("203.0.113.1")

    assert list(server._oauth_approval_attempts) == [*(f"192.0.2.{n}" for n in range(10)), "203.0.113.1"]


# Client address for per-client limits -----------------------------------------


def _request(client_host: str, headers: dict[str, str]) -> Request:
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/oauth/authorize",
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
        "client": (client_host, 51000),
    })


def test_source_key_is_the_direct_client_address(server):
    spoofed = {"cf-connecting-ip": "203.0.113.10", "x-forwarded-for": "198.51.100.20, 192.0.2.30"}

    assert server._request_source_key(_request("192.0.2.77", spoofed)) == "192.0.2.77"
    assert server._request_source_key(_request("192.0.2.77", {})) == "192.0.2.77"


def test_cimd_throttle_ignores_forwarded_headers(cimd_enabled, monkeypatch):
    server = cimd_enabled
    monkeypatch.setattr(server, "MCP_OAUTH_CIMD_PREAUTH_LIMIT_PER_MINUTE", 2)
    monkeypatch.setattr(
        server, "_download_cimd_metadata", lambda url, _max: json.dumps(_metadata_document(url)).encode("utf-8")
    )
    client = TestClient(server.app)
    params = _authorize_params(server, client_id=CIMD_CLIENT_ID)

    statuses = [
        client.get(
            "/oauth/authorize",
            params=params,
            headers={"cf-connecting-ip": f"203.0.113.{n}", "x-forwarded-for": f"198.51.100.{n}"},
        ).status_code
        for n in range(1, 4)
    ]

    assert statuses == [200, 200, 429]
    assert list(server._oauth_cimd_preauth_hits) == ["testclient"]
    # The token address fetches the same document, so it shares the limit.
    form = {**_token_form(server, "code", "v" * 64), "client_id": CIMD_CLIENT_ID}
    refused = client.post("/oauth/token", data=form)
    assert (refused.status_code, refused.json()) == (429, {"error": "rate_limited"})


def test_a_trusted_proxy_supplies_the_client_address(server):
    """With FORWARDED_ALLOW_IPS listing the proxy, uvicorn passes the real client address on."""

    seen = []

    async def app(scope, receive, send):
        seen.append(server._request_source_key(Request(scope)))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    trusted = TestClient(ProxyHeadersMiddleware(app, trusted_hosts="testclient"))
    untrusted = TestClient(ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1"))
    trusted.get("/", headers={"x-forwarded-for": "203.0.113.9"})
    untrusted.get("/", headers={"x-forwarded-for": "203.0.113.9"})

    assert seen == ["203.0.113.9", "testclient"]


# Client ID metadata documents ---------------------------------------------------


@pytest.mark.parametrize(
    "client_id",
    [
        "https://claude.ai:8443/oauth/mcp-oauth-client-metadata",
        "https://claude.ai:80/oauth/mcp-oauth-client-metadata",
        "https://claude.ai:0/oauth/mcp-oauth-client-metadata",
        "http://claude.ai/oauth/mcp-oauth-client-metadata",
        "https://user@claude.ai/oauth/mcp-oauth-client-metadata",
        "https://@claude.ai/oauth/mcp-oauth-client-metadata",
        "https://claude.ai:bad/oauth/mcp-oauth-client-metadata",
    ],
)
def test_metadata_urls_off_the_https_port_or_with_credentials_are_never_fetched(cimd_enabled, monkeypatch, client_id):
    server = cimd_enabled
    fetched = []
    monkeypatch.setattr(server, "_download_cimd_metadata", lambda url, _max: fetched.append(url))

    assert server._cimd_client_host(client_id) is None
    with pytest.raises(server.McpAuthError) as excinfo:
        server._fetch_cimd_metadata(client_id)

    assert excinfo.value.message == "invalid_client"
    assert fetched == []


def test_metadata_url_on_the_default_https_port_is_allowed(cimd_enabled):
    server = cimd_enabled

    assert server._cimd_client_host("https://claude.ai:443/oauth/mcp-oauth-client-metadata") == "claude.ai"
    assert server._cimd_client_host(CIMD_CLIENT_ID) == "claude.ai"


@pytest.mark.parametrize(
    "answers",
    [
        ["10.0.0.1"],
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["100.64.0.1"],
        ["::1"],
        ["fd00::1"],
        [PUBLIC_IP, "192.168.1.10"],
    ],
)
def test_metadata_host_with_a_non_public_address_is_never_contacted(cimd_enabled, monkeypatch, answers):
    server = cimd_enabled
    connects = []

    def resolve(host, port, *args, **kwargs):
        return [
            (socket.AF_INET6 if ":" in value else socket.AF_INET, socket.SOCK_STREAM, 6, "",
             (value, port, 0, 0) if ":" in value else (value, port))
            for value in answers
        ]

    def record_connect(sock, address):
        connects.append(address)
        raise ConnectionRefusedError("test connection refused")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket.socket, "connect", record_connect)

    with pytest.raises(server.McpAuthError) as excinfo:
        server._fetch_cimd_metadata(CIMD_CLIENT_ID)

    assert excinfo.value.message == "invalid_client"
    assert connects == []


class _MetadataHost:
    """What the loopback claude.ai server received and how it answers."""

    def __init__(self) -> None:
        self.requests: list[bytes] = []
        self.connects: list[tuple] = []
        self.stop = threading.Event()
        self.respond = self.json(_metadata_document())

    @staticmethod
    def json(document, *, status: str = "200 OK", length: bool = True, headers: tuple[str, ...] = ()):
        body = json.dumps(document).encode("utf-8") if not isinstance(document, bytes) else document

        def respond(conn, _request, _stop):
            head = [f"HTTP/1.1 {status}", "Content-Type: application/json", "Connection: close", *headers]
            if length:
                head.append(f"Content-Length: {len(body)}")
            conn.sendall(("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body)

        return respond

    def request_headers(self, index: int = 0) -> dict[str, str]:
        lines = self.requests[index].decode("latin-1").split("\r\n")[1:]
        return {
            name.strip().lower(): value.strip()
            for name, _sep, value in (line.partition(":") for line in lines if ":" in line)
        }


@pytest.fixture
def metadata_host(cimd_enabled, monkeypatch, tmp_path):
    """claude.ai over real TLS from a loopback server at a synthetic public address."""

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "claude.ai")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("claude.ai")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert_path, key_path)

    host = _MetadataHost()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    listener.settimeout(0.2)
    port = listener.getsockname()[1]

    def handle(raw):
        raw.settimeout(5)
        try:
            with server_context.wrap_socket(raw, server_side=True) as conn:
                request = b""
                while b"\r\n\r\n" not in request and len(request) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    request += chunk
                host.requests.append(request)
                host.respond(conn, request, host.stop)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

    def serve():
        while not host.stop.is_set():
            try:
                raw, _address = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=handle, args=(raw,), daemon=True).start()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()

    connect = socket.socket.connect

    def to_loopback(sock, address):
        host.connects.append(address)
        assert address[0] == PUBLIC_IP, "unexpected destination"
        return connect(sock, ("127.0.0.1", port))

    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    monkeypatch.setattr(socket.socket, "connect", to_loopback)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda name, port, *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port)),
        ]
    )
    try:
        yield host
    finally:
        host.stop.set()
        thread.join(timeout=5)
        listener.close()


def test_metadata_document_is_fetched_over_verified_tls(metadata_host):
    import mcp_server_cloud as server

    metadata = server._fetch_cimd_metadata(CIMD_CLIENT_ID)

    assert metadata == _metadata_document()
    assert metadata_host.connects == [(PUBLIC_IP, 443)]
    assert metadata_host.requests[0].startswith(b"GET /oauth/mcp-oauth-client-metadata HTTP/1.1\r\n")
    headers = metadata_host.request_headers()
    assert headers["host"] == "claude.ai"
    assert "authorization" not in headers


def test_authorize_page_accepts_a_client_with_a_fetched_metadata_document(metadata_host):
    import mcp_server_cloud as server

    resp = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server, client_id=CIMD_CLIENT_ID))

    assert resp.status_code == 200, resp.text
    assert "claude.ai is requesting read-only access" in resp.text
    assert len(metadata_host.requests) == 1


def test_metadata_fetch_ignores_proxy_settings_and_netrc(metadata_host, monkeypatch, tmp_path):
    import mcp_server_cloud as server

    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    netrc = tmp_path / ".netrc"
    netrc.write_text("machine claude.ai login someone password netrc-password-value\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HOME", str(tmp_path))

    assert server._fetch_cimd_metadata(CIMD_CLIENT_ID) == _metadata_document()
    # Straight to the metadata host, not through the proxy, and without the
    # .netrc credentials.
    assert metadata_host.connects == [(PUBLIC_IP, 443)]
    assert "authorization" not in metadata_host.request_headers()
    assert b"netrc-password-value" not in metadata_host.requests[0]


@pytest.mark.parametrize(
    ("status", "headers"),
    [
        ("302 Found", ("Location: https://claude.ai/oauth/elsewhere",)),
        ("307 Temporary Redirect", ("Location: https://claude.ai/oauth/elsewhere",)),
        ("404 Not Found", ()),
        ("500 Internal Server Error", ()),
    ],
)
def test_redirects_and_error_answers_are_refused(metadata_host, status, headers):
    import mcp_server_cloud as server

    metadata_host.respond = _MetadataHost.json(_metadata_document(), status=status, headers=headers)

    with pytest.raises(server.McpAuthError) as excinfo:
        server._fetch_cimd_metadata(CIMD_CLIENT_ID)

    assert excinfo.value.message == "invalid_client"
    assert len(metadata_host.requests) == 1, "a redirect was followed"


@pytest.mark.parametrize("length", [True, False])
def test_oversized_metadata_documents_are_refused(metadata_host, monkeypatch, length):
    import mcp_server_cloud as server

    monkeypatch.setattr(server, "MCP_OAUTH_CIMD_METADATA_MAX_BYTES", 64)
    metadata_host.respond = _MetadataHost.json(
        {**_metadata_document(), "padding": "x" * 4096}, length=length
    )

    with pytest.raises(server.McpAuthError) as excinfo:
        server._fetch_cimd_metadata(CIMD_CLIENT_ID)

    assert excinfo.value.message == "invalid_client"
    assert len(metadata_host.requests) == 1


def test_a_slow_metadata_server_is_cut_off_at_the_time_limit(metadata_host, monkeypatch):
    import mcp_server_cloud as server

    monkeypatch.setattr(server, "_CIMD_FETCH_TIMEOUT_SECONDS", 1.0)

    def drip(conn, _request, stop):
        conn.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
        for _ in range(300):
            if stop.wait(0.1):
                return
            conn.sendall(b"a")

    metadata_host.respond = drip
    started = time.monotonic()
    with pytest.raises(server.McpAuthError) as excinfo:
        server._fetch_cimd_metadata(CIMD_CLIENT_ID)
    elapsed = time.monotonic() - started

    assert excinfo.value.message == "invalid_client"
    assert len(metadata_host.requests) == 1, "the request never reached the metadata host"
    assert elapsed < 3, f"the fetch took {elapsed:.1f}s"
