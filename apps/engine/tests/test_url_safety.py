import socket

import pytest

from sleepwalker.url_safety import UnsafeURL, validate_public_http_url


def _fake_getaddrinfo(addresses):
    def fake(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in addresses]
    return fake


def test_validate_public_http_url_accepts_public_domain(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo(["93.184.216.34"]))

    assert validate_public_http_url("example.com/path?q=1#frag") == "https://example.com/path?q=1"
    assert validate_public_http_url("HTTP://Example.com") == "http://example.com"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://file:///etc/passwd",
        "javascript:alert(1)",
        "http://127.0.0.1",
        "https://localhost",
        "http://0.0.0.0",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1",
        "http://192.168.1.1",
        "http://172.16.0.1",
        "http://[::1]",
        "https://user:pass@example.com",
    ],
)
def test_validate_public_http_url_rejects_unsafe_literals(url):
    with pytest.raises(UnsafeURL):
        validate_public_http_url(url, resolve=False)


def test_validate_public_http_url_rejects_domains_resolving_private(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo(["169.254.169.254"]))

    with pytest.raises(UnsafeURL):
        validate_public_http_url("https://attacker-controlled.example")
