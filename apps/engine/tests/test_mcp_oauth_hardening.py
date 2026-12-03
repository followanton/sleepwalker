"""Hardening of the MCP OAuth sign-in page and client metadata documents.

- Sign-up from the sign-in page is off unless MCP_OAUTH_ALLOW_SIGNUP is set.
- Per-client limits key on the direct client address, never on forwarded
  headers a client can set itself.
- Client ID metadata documents are fetched over real TLS on port 443 only,
  from public addresses, without proxies, .netrc, redirects or unbounded time.
- Password and email code checks have their own attempt limits per account
  and per client address.

Network tests use a loopback TLS server for claude.ai and a synthetic public
address. Nothing reaches the internet.
"""

from __future__ import annotations

import importlib
import json
import os
import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from tests.test_mcp_server import _FakeMcpClient
from tests.test_mcp_server_security import (
    CIMD_CLIENT_ID,
    CLAUDE_REDIRECT_URI,
    STRONG_CLIENT_SECRET,
    _assert_html_security_headers,
    _authorize_params,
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
    monkeypatch.setattr(mcp_server_cloud, "_oauth_login_address_attempts", {})
    monkeypatch.setattr(mcp_server_cloud, "_oauth_login_account_failures", {})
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


# Sign-up from the sign-in page ------------------------------------------------


def test_sign_up_is_off_by_default_and_the_flag_turns_it_on(reload_server):
    module = reload_server(MCP_OAUTH_ALLOW_SIGNUP=None)
    assert module.MCP_OAUTH_ALLOW_SIGNUP is False

    module = reload_server(MCP_OAUTH_ALLOW_SIGNUP="true")
    assert module.MCP_OAUTH_ALLOW_SIGNUP is True


@pytest.mark.parametrize("mode", ["login", "signup", "verify"])
def test_sign_in_page_offers_no_sign_up_when_it_is_off(server, monkeypatch, mode):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", False)

    resp = TestClient(server.app).get("/oauth/authorize", params=_authorize_params(server, auth_mode=mode))

    assert resp.status_code == 200
    assert 'id="authorize-title">Connect Sleepwalker</h1>' in resp.text
    assert 'name="intent" value="login"' in resp.text
    for text in ("Create one", "Create account", "auth_mode=signup", 'value="signup_start"', 'value="signup_verify"'):
        assert text not in resp.text


def test_sign_in_page_links_to_sign_up_when_it_is_on(server, monkeypatch):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)
    client = TestClient(server.app)

    login = client.get("/oauth/authorize", params=_authorize_params(server))
    signup = client.get("/oauth/authorize", params=_authorize_params(server, auth_mode="signup"))

    assert "Create one" in login.text and "auth_mode=signup" in login.text
    assert 'name="intent" value="signup_start"' in signup.text


@pytest.mark.parametrize("intent", ["signup_start", "signup_verify"])
def test_sign_up_requests_never_reach_supabase_when_it_is_off(server, monkeypatch, intent):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", False)
    monkeypatch.setattr(server, "SUPABASE_URL", "http://127.0.0.1:54321")
    monkeypatch.setattr(server, "SUPABASE_ANON_KEY", "local-anon-key")
    auth_calls = []
    monkeypatch.setattr(server.requests, "post", lambda url, **_kwargs: auth_calls.append(url))

    def no_database():
        raise AssertionError("the database was used")

    monkeypatch.setattr(server, "_get_supabase_client", no_database)

    resp = TestClient(server.app).post(
        "/oauth/authorize",
        data={
            **_authorize_params(server),
            "intent": intent,
            "email": "new-user@example.com",
            "password": "correct horse battery staple",
            "otp_token": "123456",
        },
        follow_redirects=False,
    )

    assert resp.status_code == 403
    assert "Account creation is turned off on this server." in resp.text
    assert 'name="intent" value="login"' in resp.text
    assert "correct horse battery staple" not in resp.text
    assert auth_calls == []
    _assert_html_security_headers(resp)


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


# Sign-in attempt limits -----------------------------------------------------------


@pytest.fixture
def limits(server, monkeypatch):
    """Fresh attempt tables with adjustable limits."""

    monkeypatch.setattr(server, "_oauth_login_address_attempts", {})
    monkeypatch.setattr(server, "_oauth_login_account_failures", {})

    def set_limits(*, per_address=30, per_account=10, window=900):
        monkeypatch.setattr(server, "MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS", per_address)
        monkeypatch.setattr(server, "MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT", per_account)
        monkeypatch.setattr(server, "MCP_OAUTH_LOGIN_WINDOW_SECONDS", window)

    set_limits()
    return set_limits


def _fake_supabase_sign_in(server, monkeypatch, *, password="right password", error=None):
    """Replace the Supabase password check; returns the emails it was asked about."""

    calls = []

    def authenticate(email, given_password):
        calls.append(email)
        if error:
            raise server.McpAuthError(error, status_code=503)
        if given_password != password:
            raise server.McpAuthError("invalid_login", status_code=401)
        return server.OAuthUserRecord(user_id="user-1", email=email)

    monkeypatch.setattr(server, "_authenticate_sleepwalker_user", authenticate)
    monkeypatch.setattr(
        server, "_get_supabase_client", lambda: _FakeMcpClient(profiles=[{"id": "user-1", "suspended_at": None}])
    )
    return calls


def _sign_in(client, server, *, email="user@example.com", password="wrong password", headers=None):
    return client.post(
        "/oauth/authorize",
        data={**_authorize_params(server), "email": email, "password": password},
        headers=headers or {},
        follow_redirects=False,
    )


def test_sign_in_limit_settings_have_safe_defaults(reload_server):
    module = reload_server(
        MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS=None,
        MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT=None,
        MCP_OAUTH_LOGIN_WINDOW_SECONDS=None,
    )
    assert module.MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS == 30
    assert module.MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT == 10
    assert module.MCP_OAUTH_LOGIN_WINDOW_SECONDS == 900

    # An empty value means the default, like the other settings.
    module = reload_server(
        MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS="",
        MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT="0",
        MCP_OAUTH_LOGIN_WINDOW_SECONDS="60",
    )
    assert module.MCP_OAUTH_LOGIN_ATTEMPTS_PER_ADDRESS == 30
    assert module.MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT == 0
    assert module.MCP_OAUTH_LOGIN_WINDOW_SECONDS == 60


def test_wrong_passwords_for_one_account_are_limited(server, monkeypatch, limits):
    limits(per_account=3)
    calls = _fake_supabase_sign_in(server, monkeypatch)
    client = TestClient(server.app)

    for _ in range(3):
        resp = _sign_in(client, server)
        assert resp.status_code == 200
        assert "Email or password is incorrect." in resp.text

    # The same account, spelled differently and with the right password, waits.
    blocked = _sign_in(client, server, email="  USER@Example.com ", password="right password")
    assert blocked.status_code == 429
    assert "Too many sign-in attempts. Wait a few minutes and try again." in blocked.text
    _assert_html_security_headers(blocked)
    assert len(calls) == 3

    # Another account from the same address is not affected.
    assert _sign_in(client, server, email="other@example.com", password="right password").status_code == 302
    # The email itself is not kept in memory, only a hash of it.
    assert "user@example.com" not in json.dumps(list(server._oauth_login_account_failures))


def test_attempts_from_one_address_are_limited_whatever_it_claims_to_forward(server, monkeypatch, limits):
    limits(per_address=3)
    calls = _fake_supabase_sign_in(server, monkeypatch)
    client = TestClient(server.app)

    for n in range(3):
        resp = _sign_in(client, server, email=f"user{n}@example.com", headers={"x-forwarded-for": f"203.0.113.{n}"})
        assert resp.status_code == 200

    blocked = _sign_in(
        client,
        server,
        email="someone@example.com",
        password="right password",
        headers={"x-forwarded-for": "198.51.100.1", "cf-connecting-ip": "198.51.100.2"},
    )
    assert blocked.status_code == 429
    assert len(calls) == 3


def test_a_successful_sign_in_clears_the_account_failures(server, monkeypatch, limits):
    limits(per_account=3)
    _fake_supabase_sign_in(server, monkeypatch)
    client = TestClient(server.app)

    assert [_sign_in(client, server).status_code for _ in range(2)] == [200, 200]
    assert _sign_in(client, server, password="right password").status_code == 302
    assert server._oauth_login_account_failures == {}
    assert [_sign_in(client, server).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_failures_outside_the_window_no_longer_count(server, monkeypatch, limits):
    limits(per_account=2, per_address=2, window=60)
    calls = _fake_supabase_sign_in(server, monkeypatch)
    long_ago = time.monotonic() - 3600
    server._oauth_login_account_failures[server._oauth_login_account_key("user@example.com")] = [long_ago] * 5
    server._oauth_login_address_attempts["testclient"] = [long_ago] * 5

    resp = _sign_in(TestClient(server.app), server, password="right password")

    assert resp.status_code == 302
    assert calls == ["user@example.com"]


def test_an_unavailable_sign_in_service_is_not_counted_against_the_account(server, monkeypatch, limits):
    limits(per_account=2)
    calls = _fake_supabase_sign_in(server, monkeypatch, error="login_unavailable")
    client = TestClient(server.app)

    for _ in range(4):
        resp = _sign_in(client, server)
        assert resp.status_code == 200
        assert "temporarily unavailable" in resp.text

    assert len(calls) == 4
    assert server._oauth_login_account_failures == {}


def test_wrong_email_codes_are_limited_per_account(server, monkeypatch, limits):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)
    limits(per_account=2)
    checked = []

    def verify(email, token):
        checked.append(token)
        raise server.McpAuthError("invalid_verification_code", status_code=400)

    monkeypatch.setattr(server, "_verify_sleepwalker_signup_otp", verify)
    monkeypatch.setattr(server, "_get_supabase_client", lambda: _FakeMcpClient())
    client = TestClient(server.app)
    form = {**_authorize_params(server), "intent": "signup_verify", "email": "new-user@example.com"}

    for code in ("111111", "222222"):
        resp = client.post("/oauth/authorize", data={**form, "otp_token": code})
        assert resp.status_code == 200
        assert "That code is invalid or expired" in resp.text

    blocked = client.post("/oauth/authorize", data={**form, "otp_token": "333333"})
    assert blocked.status_code == 429
    assert "Too many sign-in attempts" in blocked.text
    assert checked == ["111111", "222222"]


def test_sign_up_attempts_count_against_the_address(server, monkeypatch, limits):
    monkeypatch.setattr(server, "MCP_OAUTH_ALLOW_SIGNUP", True)
    limits(per_address=2)
    started = []

    def start_signup(email, password):
        started.append(email)
        return email, None

    monkeypatch.setattr(server, "_start_sleepwalker_signup", start_signup)
    client = TestClient(server.app)
    form = {**_authorize_params(server), "intent": "signup_start", "password": "correct horse battery staple"}

    statuses = [
        client.post("/oauth/authorize", data={**form, "email": f"new{n}@example.com"}).status_code for n in range(3)
    ]

    assert statuses == [200, 200, 429]
    assert started == ["new0@example.com", "new1@example.com"]


def test_concurrent_guesses_cannot_pass_the_account_limit(server, limits):
    limits(per_account=5, per_address=0)
    account = server._oauth_login_account_key("user@example.com")
    barrier = threading.Barrier(20)
    outcomes = []

    def attempt():
        barrier.wait()
        try:
            server._start_sign_in_attempt("192.0.2.1", account)
            outcomes.append("counted")
        except server.McpAuthError as exc:
            outcomes.append(exc.message)

    threads = [threading.Thread(target=attempt) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert outcomes.count("counted") == 5
    assert outcomes.count("too_many_attempts") == 15


def test_limits_set_to_zero_are_off(server, monkeypatch, limits):
    limits(per_address=0, per_account=0)
    calls = _fake_supabase_sign_in(server, monkeypatch)
    client = TestClient(server.app)

    assert all(_sign_in(client, server).status_code == 200 for _ in range(35))
    assert len(calls) == 35
    assert server._oauth_login_address_attempts == {}
    assert server._oauth_login_account_failures == {}


def test_attempt_tables_stay_bounded(server, monkeypatch, limits):
    monkeypatch.setattr(server, "_OAUTH_LOGIN_MAX_TRACKED_KEYS", 20)

    for n in range(200):
        server._start_sign_in_attempt(f"192.0.2.{n}", server._oauth_login_account_key(f"user{n}@example.com"))

    assert len(server._oauth_login_address_attempts) <= 20
    assert len(server._oauth_login_account_failures) <= 20
    # The newest entries are kept.
    assert "192.0.2.199" in server._oauth_login_address_attempts
