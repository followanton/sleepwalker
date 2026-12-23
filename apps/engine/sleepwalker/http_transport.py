"""Public-network-only transport for untrusted page URLs.

Validate DNS answers at connection time and connect to the numeric address.
The standard HTTPS connection retains certificate checks and hostname/SNI.

A fetch can also run under one absolute time limit (fetch_deadline). Every
connection it opens, redirects included, then looks up its host and connects
within the remaining time and registers its socket; when the time is up, a
timer shuts the sockets down, which ends any read that is still waiting.
Per-read socket timeouts alone cannot do this: a server that sends one byte
just before each timeout keeps a read going for as long as it likes.
"""

import contextvars
import http.client
import ipaddress
import math
import socket
import threading
import time
from contextlib import contextmanager
from typing import Iterator, List, Optional
from urllib.request import HTTPHandler, HTTPSHandler, ProxyHandler, build_opener

from .dns_lookup import lookups_end_by
from .url_safety import UnsafeURL, _is_forbidden_ip, _resolve_host


class FetchDeadline:
    """One absolute time limit shared by every connection of a fetch."""

    def __init__(self, seconds: float) -> None:
        self.seconds = max(0.0, float(seconds))
        self.deadline = time.monotonic() + self.seconds
        self.expired = False
        self._lock = threading.Lock()
        self._sockets: List[socket.socket] = []
        self._timer = threading.Timer(self.seconds, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    @property
    def reached(self) -> bool:
        """True once the time is up, even before the timer has run."""

        return self.expired or self.remaining() <= 0

    def register(self, sock: socket.socket) -> None:
        """Watch a connected socket. A duplicate descriptor keeps it reachable
        after TLS wraps the original socket object."""

        try:
            watched = sock.dup()
        except OSError:
            return
        with self._lock:
            expired = self.expired
            if not expired:
                self._sockets.append(watched)
        if expired:
            self._shutdown(watched)
            watched.close()

    def _expire(self) -> None:
        with self._lock:
            self.expired = True
            sockets = list(self._sockets)
        for sock in sockets:
            self._shutdown(sock)

    @staticmethod
    def _shutdown(sock: socket.socket) -> None:
        # Shutting the connection down wakes a read blocked in another thread;
        # closing a descriptor does not.
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        self._timer.cancel()
        with self._lock:
            sockets, self._sockets = self._sockets, []
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass


_active_deadline: contextvars.ContextVar[Optional[FetchDeadline]] = contextvars.ContextVar(
    "sleepwalker_fetch_deadline", default=None
)


@contextmanager
def fetch_deadline(seconds: float) -> Iterator[FetchDeadline]:
    """Run the fetch in this block under one absolute time limit."""

    deadline = FetchDeadline(seconds)
    token = _active_deadline.set(deadline)
    try:
        with lookups_end_by(deadline.deadline):
            yield deadline
    finally:
        _active_deadline.reset(token)
        deadline.close()


def _public_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    host, port = address
    effective_timeout = socket.getdefaulttimeout() if timeout is socket._GLOBAL_DEFAULT_TIMEOUT else timeout
    fetch_limit = _active_deadline.get()
    if fetch_limit is not None:
        fetch_remaining = fetch_limit.remaining()
        if fetch_remaining <= 0:
            raise TimeoutError("Fetch time limit reached")
        effective_timeout = fetch_remaining if effective_timeout is None else min(effective_timeout, fetch_remaining)
    deadline = None if effective_timeout is None else time.monotonic() + effective_timeout

    with lookups_end_by(math.inf if deadline is None else deadline):
        addresses = _resolve_host(host, port)
    # Reject mixed public/private answers too, before trying any connection.
    for value in addresses:
        try:
            ipaddress.ip_address(value)
        except ValueError as exc:
            raise UnsafeURL("Invalid destination address") from exc
        if _is_forbidden_ip(value) or "%" in value:
            raise UnsafeURL("URL hostname resolves to a non-public address")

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
            if fetch_limit is not None:
                fetch_limit.register(sock)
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
