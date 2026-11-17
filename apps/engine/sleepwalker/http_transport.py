"""Public-network-only transport for untrusted page URLs.

Validate DNS answers at connection time and connect to the numeric address.
The standard HTTPS connection retains certificate checks and hostname/SNI.
"""

import http.client
import ipaddress
import socket
import time
from urllib.request import HTTPHandler, HTTPSHandler, ProxyHandler, build_opener

from .url_safety import UnsafeURL, _is_forbidden_ip, _resolve_host


def _public_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    host, port = address
    addresses = _resolve_host(host, port)
    # Reject mixed public/private answers too, before trying any connection.
    for value in addresses:
        try:
            ipaddress.ip_address(value)
        except ValueError as exc:
            raise UnsafeURL("Invalid destination address") from exc
        if _is_forbidden_ip(value) or "%" in value:
            raise UnsafeURL("URL hostname resolves to a non-public address")

    effective_timeout = socket.getdefaulttimeout() if timeout is socket._GLOBAL_DEFAULT_TIMEOUT else timeout
    deadline = None if effective_timeout is None else time.monotonic() + effective_timeout
    last_error = None
    for value in dict.fromkeys(addresses):
        ip = ipaddress.ip_address(value)
        family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise TimeoutError("Public connection timed out")
            sock.settimeout(remaining)
            if source_address:
                sock.bind(source_address)
            target = (str(ip), port, 0, 0) if ip.version == 6 else (str(ip), port)
            sock.connect(target)
            return sock
        except OSError as exc:
            sock.close()
            last_error = exc
    raise last_error or OSError("No public destination addresses")


class _PublicConnectionMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Used by HTTPConnection.connect and, through it, HTTPSConnection.connect.
        self._create_connection = _public_connection

    def set_tunnel(self, *args, **kwargs):
        raise UnsafeURL("Proxies are not supported for page fetching")


class _PublicHTTPConnection(_PublicConnectionMixin, http.client.HTTPConnection):
    pass


class _PublicHTTPSConnection(_PublicConnectionMixin, http.client.HTTPSConnection):
    pass


class _PublicHTTPHandler(HTTPHandler):
    def http_open(self, request):
        if request.has_proxy():
            raise UnsafeURL("Proxies are not supported for page fetching")
        return self.do_open(_PublicHTTPConnection, request)


class _PublicHTTPSHandler(HTTPSHandler):
    def https_open(self, request):
        if request.has_proxy():
            raise UnsafeURL("Proxies are not supported for page fetching")
        return self.do_open(_PublicHTTPSConnection, request, context=self._context)


def public_http_opener(*handlers):
    # Do not inherit HTTP(S)_PROXY from the host environment.
    return build_opener(ProxyHandler({}), _PublicHTTPHandler(), _PublicHTTPSHandler(), *handlers)
