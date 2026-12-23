from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

from .dns_lookup import look_up


class UnsafeURL(ValueError):
    """Raised when a user-provided URL is not safe for backend fetching."""


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "broadcasthost",
    "metadata.google.internal",
}

# Special ranges that Python counts as public, in every version or in some.
_SPECIAL_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "168.63.129.16/32",  # Azure: platform services that every VM can reach
        "192.0.0.0/24",  # protocol assignments
        "192.88.99.0/24",  # 6to4 relays
        "2001::/23",  # protocol assignments, including Teredo
        "2002::/16",  # 6to4, which can contain a private IPv4 address
        "3fff::/20",  # documentation
        "fec0::/10",  # site-local, the old private range
    )
)
# Networks without IPv4 reach public IPv4 addresses through this range.
_NAT64_NETWORK = ipaddress.ip_network("64:ff9b::/96")


def _is_forbidden_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return _is_forbidden_ip(str(ip.ipv4_mapped))
    if ip in _NAT64_NETWORK:
        return _is_forbidden_ip(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))

    return any(
        (
            not ip.is_global,
            ip.is_loopback,
            ip.is_link_local,
            ip.is_multicast,
            ip.is_reserved,
            ip.is_unspecified,
            *(ip in network for network in _SPECIAL_NETWORKS),
        )
    )


def _resolve_host(hostname: str, port: int) -> tuple[str, ...]:
    try:
        infos = look_up(hostname, port)
    except TimeoutError as exc:
        raise UnsafeURL("URL hostname could not be resolved in time") from exc
    except socket.gaierror as exc:
        raise UnsafeURL("URL hostname could not be resolved") from exc
    except OSError as exc:
        raise UnsafeURL("URL hostname could not be resolved safely") from exc

    addresses: list[str] = []
    for info in infos:
        try:
            addresses.append(str(info[4][0]))
        except Exception:
            continue
    if not addresses:
        raise UnsafeURL("URL hostname resolved to no addresses")
    return tuple(addresses)


def validate_public_http_url(raw_url: str, *, resolve: bool = True) -> str:
    """Normalize and validate a URL before any server-side fetch.

    Allows only public http(s) URLs. Blocks local files, loopback, link-local,
    private networks, reserved ranges, credentials in URLs, and hostnames that
    resolve to forbidden IP addresses.
    """

    raw = (raw_url or "").strip()
    if not raw:
        raise UnsafeURL("URL is required")
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        raise UnsafeURL("URL contains control characters")

    try:
        first_parse = urlsplit(raw)
    except ValueError as exc:
        raise UnsafeURL("URL is malformed") from exc
    if first_parse.scheme and first_parse.scheme.lower() not in {"http", "https"}:
        raise UnsafeURL("URL scheme is not allowed")

    if not first_parse.scheme:
        raw = f"https://{raw}"

    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL("URL is malformed") from exc
    if port is not None and not 1 <= port <= 65535:
        raise UnsafeURL("URL port is invalid")
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise UnsafeURL("URL scheme is not allowed")

    if parts.username is not None or parts.password is not None:
        raise UnsafeURL("URL credentials are not allowed")

    hostname = (parts.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeURL("URL hostname is required")

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost"):
        raise UnsafeURL("URL hostname is not public")

    if hostname == "file":
        raise UnsafeURL("URL hostname is not public")

    if _is_forbidden_ip(hostname):
        raise UnsafeURL("URL IP address is not public")

    port = port or (443 if scheme == "https" else 80)
    if resolve:
        for address in _resolve_host(hostname, port):
            if _is_forbidden_ip(address):
                raise UnsafeURL("URL hostname resolves to a non-public address")

    # Drop fragments; they are never needed for backend fetching.
    return urlunsplit((scheme, parts.netloc.lower(), parts.path, parts.query, ""))
