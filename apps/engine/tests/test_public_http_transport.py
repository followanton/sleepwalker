import ast
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from sleepwalker import http_transport, url_safety
from sleepwalker.fetchers import fetch_ssr_html


PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def public_server(monkeypatch):
    """A synthetic public address mapped to a local HTTP fixture, never the internet."""
    requests = []
    connections = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Host")))
            if self.path == "/private":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/private")
            elif self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/final")
            elif self.path == "/loop":
                self.send_response(302)
                self.send_header("Location", "/loop")
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(b"<html><title>Public fixture</title><body>Safe content</body></html>")

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    connect = socket.socket.connect

    def fixture_connect(sock, address):
        connections.append(address)
        assert address[0] == PUBLIC_IP, "Unexpected destination"
        return connect(sock, ("127.0.0.1", server.server_port))

    monkeypatch.setattr(socket.socket, "connect", fixture_connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port)),
    ])
    try:
        yield requests, connections
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_static_get_preserves_host_and_ignores_environment_proxy(public_server, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    html, error, *_ = fetch_ssr_html("http://public.example/path")
    assert error is None
    assert "Safe content" in html
    requests, connections = public_server
    assert requests == [("/path", "public.example")]
    assert connections == [(PUBLIC_IP, 80)]


def test_changed_dns_after_validation_is_blocked(public_server, monkeypatch):
    addresses = iter([PUBLIC_IP, "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(addresses), port)),
    ])
    html, error, *_ = fetch_ssr_html("http://rebinding.example/")
    assert html is None
    assert error
    assert public_server == ([], [])


@pytest.mark.parametrize("value", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1", "::ffff:127.0.0.1", "fe80::1", "64:ff9b::7f00:1", "2002:7f00:1::", "not-an-address"])
def test_private_or_invalid_dns_answer_never_connects(monkeypatch, value):
    monkeypatch.setattr(http_transport, "_resolve_host", lambda *a: (PUBLIC_IP, value))
    create_socket = Mock(side_effect=AssertionError("Must not connect"))
    monkeypatch.setattr(socket, "socket", create_socket)
    with pytest.raises(url_safety.UnsafeURL):
        http_transport._public_connection(("example.test", 80), timeout=1)
    create_socket.assert_not_called()


def test_connection_resolves_once_and_uses_numeric_address(monkeypatch):
    resolve = Mock(return_value=("2606:4700:4700::1111",))
    monkeypatch.setattr(http_transport, "_resolve_host", resolve)
    sock = Mock()
    monkeypatch.setattr(socket, "socket", Mock(return_value=sock))
    assert http_transport._public_connection(("public.example", 443), 5) is sock
    resolve.assert_called_once_with("public.example", 443)
    sock.connect.assert_called_once_with(("2606:4700:4700::1111", 443, 0, 0))


def test_https_retains_hostname_verification_and_sni(monkeypatch):
    sock = Mock()
    monkeypatch.setattr(http_transport, "_public_connection", Mock(return_value=sock))
    connection = http_transport._PublicHTTPSConnection("public.example", timeout=5)
    assert connection._context.verify_mode == ssl.CERT_REQUIRED
    assert connection._context.check_hostname is True
    wrap = Mock(return_value=sock)
    monkeypatch.setattr(connection._context, "wrap_socket", wrap)
    connection.connect()
    wrap.assert_called_once_with(sock, server_hostname="public.example")
    connection.close()


def test_private_redirect_is_blocked_before_second_request(public_server):
    html, error, *_ = fetch_ssr_html("http://public.example/private")
    assert html is None and error
    assert len(public_server[0]) == 1
    assert len(public_server[1]) == 1


def test_public_redirect_is_followed_and_recorded(public_server):
    from sleepwalker.state_manager import state_manager

    html, error, *_ = fetch_ssr_html("http://public.example/redirect")
    assert error is None
    assert "Safe content" in html
    trace = state_manager.get_ssr_raw_trace()
    assert trace.final_url == "http://public.example/final"
    assert [step["status"] for step in trace.redirect_chain] == [302, 200]
    assert len(public_server[0]) == 2


def test_redirect_loop_stops_with_an_error(public_server):
    _html, error, *_ = fetch_ssr_html("http://public.example/loop")
    assert error and "302" in error
    assert len(public_server[0]) <= 11


def test_engine_fetches_are_browser_free():
    tree = ast.parse(Path(__file__).resolve().parents[1].joinpath("engine_service.py").read_text())
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == "process_url"]
    assert calls
    for call in calls:
        assert any(keyword.arg == "allow_browser" and isinstance(keyword.value, ast.Constant)
                   and keyword.value.value is False for keyword in call.keywords)


def test_core_and_mcp_code_never_imports_a_browser():
    root = Path(__file__).resolve().parents[1]
    files = sorted((root / "sleepwalker").rglob("*.py")) + [
        root / name
        for name in (
            "mcp_server_cloud.py",
            "mcp_tools.py",
            "sleepwalker_mcp.py",
            "local_backend.py",
            "local_store.py",
            "local_views.py",
            "request_fields.py",
            "mcp_security.py",
            "mcp_cloud_smoke.py",
            "mcp_oauth_smoke.py",
        )
    ]
    for path in files:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not any(name.split(".")[0] == "playwright" for name in names), path


@pytest.mark.parametrize("url", ["http://[broken/", "http://public.example:invalid/", "http://public.example:0/", "http://public.example:99999/", "http://pub\nlic.example/"])
def test_malformed_url_is_a_controlled_rejection(url):
    with pytest.raises(url_safety.UnsafeURL):
        url_safety.validate_public_http_url(url, resolve=False)


def test_real_tls_accepts_trusted_hostname_and_rejects_mismatch(monkeypatch, tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "public.example")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("public.example")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.headers.get("Host"))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html><body>Verified HTTPS</body></html>")
        def log_message(self, *_args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connect = socket.socket.connect
    def local_connect(sock, address):
        assert address[0] == PUBLIC_IP
        return connect(sock, ("127.0.0.1", server.server_port))
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))])
    try:
        html, error, *_ = fetch_ssr_html("https://public.example/")
        assert error is None and "Verified HTTPS" in html
        html, error, *_ = fetch_ssr_html("https://wrong.example/")
        assert html is None and error
        assert requests == ["public.example"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
