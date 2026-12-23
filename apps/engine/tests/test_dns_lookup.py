"""A slow name server only delays the request that asked, and never for long."""

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from sleepwalker import dns_lookup, http_transport
from sleepwalker.url_safety import UnsafeURL, validate_public_http_url

PUBLIC_IP = "93.184.216.34"
NOT_IN_TIME = "could not be resolved in time"


class _NameServer:
    """Answers at once, except for names that start with "slow"."""

    def __init__(self):
        self.asked = []
        self.answer_slow_names = threading.Event()

    def getaddrinfo(self, host, port, **kwargs):
        self.asked.append(host)
        if host.startswith("slow"):
            self.answer_slow_names.wait(20)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]


@pytest.fixture
def name_server(monkeypatch):
    server = _NameServer()
    monkeypatch.setattr(socket, "getaddrinfo", server.getaddrinfo)
    monkeypatch.setattr(dns_lookup, "SLOW_AFTER_SECONDS", 0.1)
    monkeypatch.setattr(dns_lookup, "MAX_LOOKUP_SECONDS", 0.3)
    yield server
    server.answer_slow_names.set()
    _wait_until_no_lookup_runs()


def _wait_until_no_lookup_runs():
    end = time.monotonic() + 5
    while dns_lookup._running:
        assert time.monotonic() < end, "a lookup is still registered"
        time.sleep(0.01)


def _seconds_until_refused(call) -> float:
    start = time.monotonic()
    with pytest.raises((UnsafeURL, OSError)):
        call()
    return time.monotonic() - start


def test_slow_lookup_ends_after_the_limit(name_server):
    with pytest.raises(UnsafeURL, match=NOT_IN_TIME):
        validate_public_http_url("https://slow.example/")
    assert _seconds_until_refused(lambda: validate_public_http_url("https://slow.example/")) < 1


def test_other_names_are_not_delayed(name_server):
    slow = [f"https://slow{number}.example/" for number in range(40)]
    with ThreadPoolExecutor(40) as requests:
        waiting = [requests.submit(validate_public_http_url, url) for url in slow]
        while len(name_server.asked) < 40:
            time.sleep(0.001)
        start = time.monotonic()
        assert validate_public_http_url("https://fast.example/") == "https://fast.example/"
        assert time.monotonic() - start < 0.2
        for request in waiting:
            with pytest.raises(UnsafeURL, match=NOT_IN_TIME):
                request.result()


@pytest.mark.parametrize("names", ["one name", "many names"])
def test_slow_lookups_do_not_hold_all_request_threads(names, name_server, monkeypatch):
    monkeypatch.setattr(dns_lookup, "MAX_LOOKUP_SECONDS", 3)
    slow = [f"https://slow{number if names == 'many names' else ''}.example/" for number in range(40)]
    with ThreadPoolExecutor(40) as request_threads:
        start = time.monotonic()
        waiting = [request_threads.submit(validate_public_http_url, url) for url in slow]
        # This request gets a thread as soon as one of the 40 is free again.
        request_threads.submit(validate_public_http_url, "https://fast.example/").result()
        assert time.monotonic() - start < 1
        # The ones that may wait longer still get their answer.
        time.sleep(0.2)
        assert sum(not request.done() for request in waiting) == dns_lookup.MAX_SLOW_WAITS
        name_server.answer_slow_names.set()
        accepted = sum(request.exception() is None for request in waiting)
        assert accepted == dns_lookup.MAX_SLOW_WAITS


def test_one_slow_name_takes_one_place(name_server):
    with ThreadPoolExecutor(20) as requests:
        waiting = [requests.submit(dns_lookup.look_up, "slow.example", 443) for _ in range(20)]
        for request in waiting:
            with pytest.raises(TimeoutError):
                request.result()
    assert name_server.asked == ["slow.example"]
    assert list(dns_lookup._running) == [("slow.example", 443)]


def test_requests_that_wait_together_get_the_same_answer(name_server, monkeypatch):
    monkeypatch.setattr(dns_lookup, "MAX_LOOKUP_SECONDS", 5)
    with ThreadPoolExecutor(5) as requests:
        waiting = [requests.submit(dns_lookup.look_up, "slow.example", 443) for _ in range(5)]
        while not name_server.asked:
            time.sleep(0.001)
        name_server.answer_slow_names.set()
        assert {request.result()[0][4] for request in waiting} == {(PUBLIC_IP, 443)}


def test_number_of_running_lookups_is_limited(name_server, monkeypatch):
    monkeypatch.setattr(dns_lookup, "MAX_RUNNING_LOOKUPS", 3)
    for name in ("slow1.example", "slow2.example", "slow3.example"):
        with pytest.raises(TimeoutError):
            dns_lookup.look_up(name, 443)
    refused_after = _seconds_until_refused(lambda: dns_lookup.look_up("fast.example", 443))
    assert refused_after < 0.2
    assert "fast.example" not in name_server.asked

    name_server.answer_slow_names.set()
    _wait_until_no_lookup_runs()
    assert dns_lookup.look_up("fast.example", 443)[0][4] == (PUBLIC_IP, 443)


def test_every_lookup_asks_again(name_server):
    dns_lookup.look_up("fast.example", 443)
    dns_lookup.look_up("fast.example", 443)
    assert name_server.asked == ["fast.example"] * 2


def test_failed_lookup_is_reported(name_server, monkeypatch):
    def fail(host, port, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "unknown name")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(UnsafeURL, match="could not be resolved$"):
        validate_public_http_url("https://unknown.example/")
    assert dns_lookup._running == {}


def test_lookups_end_with_the_fetch(name_server, monkeypatch):
    monkeypatch.setattr(dns_lookup, "MAX_LOOKUP_SECONDS", 5)

    def connect():
        http_transport._public_connection(("slow.example", 443), timeout=5)

    with http_transport.fetch_deadline(0.2):
        # A redirect is checked first, then the connection looks the name up again.
        assert _seconds_until_refused(lambda: validate_public_http_url("https://slow.example/")) < 1
        assert _seconds_until_refused(connect) < 0.2


def test_lookups_end_with_the_connection_timeout(name_server, monkeypatch):
    monkeypatch.setattr(dns_lookup, "MAX_LOOKUP_SECONDS", 5)

    def connect():
        http_transport._public_connection(("slow.example", 443), timeout=0.2)

    assert _seconds_until_refused(connect) < 1
