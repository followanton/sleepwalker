"""One absolute time limit for a whole page fetch, and only common charsets.

Per-read socket timeouts do not bound a fetch: a server that sends one byte
just before each timeout keeps the status line, the headers, a redirect chain
or the body going for as long as it likes. These servers run on loopback
behind a synthetic public address, so nothing leaves the machine.
"""

import socket
import threading
import time

import pytest

import sleepwalker.fetchers as fetchers
from sleepwalker import http_transport
from sleepwalker.fetchers import fetch_ssr_html

PUBLIC_IP = "93.184.216.34"
LIMIT_SECONDS = 1.0
# Generous: the limit is 1 second, and the old behavior took 8 seconds or more.
MAX_ELAPSED = 4.0


@pytest.fixture
def slow_server(monkeypatch):
    """A raw loopback server that answers every connection with handler(conn, path)."""

    monkeypatch.setattr(fetchers, "_MIN_FETCH_SECONDS", 0.1)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    state = {"handler": None, "stop": threading.Event(), "requests": []}

    def serve():
        while not state["stop"].is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=answer, args=(conn,), daemon=True).start()

    def answer(conn):
        with conn:
            try:
                request = conn.recv(65536).decode("latin-1")
                path = request.split(" ", 2)[1] if " " in request else "/"
                state["requests"].append(path)
                state["handler"](conn, path, state["stop"])
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    connect = socket.socket.connect

    def fixture_connect(sock, address):
        assert address[0] == PUBLIC_IP, "Unexpected destination"
        return connect(sock, ("127.0.0.1", port))

    monkeypatch.setattr(socket.socket, "connect", fixture_connect)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, p, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, p)),
    ])
    try:
        yield state
    finally:
        state["stop"].set()
        listener.close()


def _drip(conn, data, stop, interval=0.1):
    for byte in data:
        if stop.is_set():
            return
        conn.sendall(bytes([byte]))
        time.sleep(interval)


def _timed_fetch(path="/"):
    started = time.monotonic()
    result = fetch_ssr_html(f"http://public.example{path}", timeout=LIMIT_SECONDS)
    return result, time.monotonic() - started


def test_a_body_sent_one_byte_at_a_time_stops_at_the_limit(slow_server):
    def handler(conn, path, stop):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 100000\r\n\r\n<html>")
        _drip(conn, b"x" * 200, stop)

    slow_server["handler"] = handler
    (html, error, *_), elapsed = _timed_fetch()

    assert elapsed < MAX_ELAPSED
    # What arrived in time is kept, as with the size caps.
    assert error is None and html.startswith("<html>")


def test_headers_sent_one_byte_at_a_time_stop_at_the_limit(slow_server):
    def handler(conn, path, stop):
        conn.sendall(b"HTTP/1.1 200 OK\r\n")
        _drip(conn, b"X-Slow: " + b"a" * 200, stop)

    slow_server["handler"] = handler
    (html, error, *_), elapsed = _timed_fetch()

    assert elapsed < MAX_ELAPSED
    assert html is None
    assert error == "The page did not load within 1 seconds"


def test_a_slow_redirect_chain_shares_one_limit(slow_server):
    def handler(conn, path, stop):
        hop = int(path.rsplit("/", 1)[-1] or 0)
        time.sleep(0.4)
        conn.sendall(f"HTTP/1.1 302 Found\r\nLocation: /hop/{hop + 1}\r\nContent-Length: 0\r\n\r\n".encode())

    slow_server["handler"] = handler
    (html, error, *_), elapsed = _timed_fetch("/hop/0")

    assert elapsed < MAX_ELAPSED
    assert html is None and error == "The page did not load within 1 seconds"
    # Each hop answered well within the per-read timeout; only the shared
    # limit stopped the chain after a few of them.
    assert len(slow_server["requests"]) <= 4


def test_the_limit_ends_a_blocked_read_on_a_registered_socket():
    reader, writer = socket.socketpair()
    reader.settimeout(10)
    try:
        limit = http_transport.FetchDeadline(0.3)
        limit.register(reader)
        started = time.monotonic()
        data = reader.recv(1024)
        elapsed = time.monotonic() - started
        limit.close()
    finally:
        reader.close()
        writer.close()
    assert data == b""
    assert elapsed < 3
    assert limit.expired


def test_connections_opened_after_the_limit_are_refused(monkeypatch):
    monkeypatch.setattr(http_transport, "_resolve_host", lambda *a: (PUBLIC_IP,))
    with http_transport.fetch_deadline(0) as limit:
        time.sleep(0.05)
        with pytest.raises(TimeoutError):
            http_transport._public_connection(("public.example", 80), timeout=5)
    assert limit.expired


@pytest.mark.parametrize("label", ["punycode", "idna", "utf-7", "rot13", "uu", "unknown-charset"])
def test_uncommon_charsets_decode_as_utf8(slow_server, label):
    body = "<html><title>Café menu</title><body>hello-world</body></html>".encode("utf-8")

    def handler(conn, path, stop):
        conn.sendall(
            f"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset={label}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n".encode() + body
        )

    slow_server["handler"] = handler
    (html, error, *_), _ = _timed_fetch()

    assert error is None
    assert html == body.decode("utf-8")


@pytest.mark.parametrize(
    "header,expected",
    [
        ("text/html; charset=windows-1252", "cp1252"),
        ("text/html; charset=\"Shift_JIS\"", "shift_jis"),
        ("text/html; charset=ISO-8859-1", "iso8859-1"),
        ("text/html; charset=windows-874", "cp874"),
        ("text/html;charset=gb2312", "gb2312"),
        ("text/html", "utf-8"),
        ("text/html; charset=punycode", "utf-8"),
    ],
)
def test_common_web_charsets_are_kept(header, expected):
    assert fetchers._charset_codec(header) == expected


def test_punycode_body_is_not_decoded_as_punycode():
    # Punycode decoding takes quadratic time; a hostile page must not pick it.
    hostile = b"a" * 50_000 + b"-" + b"9" * 50_000
    started = time.monotonic()
    text = fetchers._decode_body(hostile, "text/html; charset=punycode")
    assert time.monotonic() - started < 1
    assert text == hostile.decode("utf-8")
