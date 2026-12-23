import socket

import pytest

from sleepwalker.url_safety import UnsafeURL, _is_forbidden_ip, validate_public_http_url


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


@pytest.mark.parametrize(
    "address",
    [
        "168.63.129.16",
        "100.64.0.1",
        "192.0.0.10",
        "192.0.2.1",
        "192.88.99.1",
        "198.18.0.1",
        "198.51.100.1",
        "203.0.113.1",
        "224.0.0.1",
        "255.255.255.255",
        "::ffff:168.63.129.16",
        "::ffff:10.0.0.1",
        "64:ff9b::a83f:8110",
        "64:ff9b::a00:1",
        "64:ff9b:1::1",
        "2001::1",
        "2001:20::1",
        "2001:db8::1",
        "2002:a00:1::1",
        "2002:5db8:d822::1",
        "3fff::1",
        "fd00:ec2::254",
        "fe80::1",
        "fec0::1",
        "feff:ffff::1",
        "ff02::1",
    ],
)
def test_special_addresses_are_refused(address, monkeypatch):
    host = f"[{address}]" if ":" in address else address
    with pytest.raises(UnsafeURL):
        validate_public_http_url(f"http://{host}/", resolve=False)

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo(["93.184.216.34", address]))
    with pytest.raises(UnsafeURL):
        validate_public_http_url("https://attacker-controlled.example")


@pytest.mark.parametrize(
    "address",
    ["93.184.216.34", "168.63.129.17", "2001:200::1", "2606:2800:220:1::1", "64:ff9b::5db8:d822"],
)
def test_public_addresses_are_accepted(address, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo([address]))
    assert validate_public_http_url("https://www.example.com") == "https://www.example.com"


def test_only_global_unicast_ipv6_addresses_are_public():
    # 2000::/3 is the only range that the internet uses, apart from 64:ff9b::/96 above.
    public = {start for start in range(0x10000) if not _is_forbidden_ip(f"{start:x}:1000::1")}
    assert public == set(range(0x2000, 0x4000)) - {0x2002}
