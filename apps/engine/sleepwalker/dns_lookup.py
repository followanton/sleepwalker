"""DNS lookups with a time limit.

socket.getaddrinfo has no time limit of its own. A slow name server can keep it
waiting for half a minute or longer, and a thread that waits there cannot be
stopped. So each lookup runs in its own thread, and whoever asked stops waiting
when the time is up. The thread that is left behind ends when the system gives
up, and until then it counts as running.

Requests for the same name share one lookup, so a slow name never takes more
than one of the places. Answers are not kept: a name is looked up again right
before the connection, and that answer has to be a new one.
"""

import math
import socket
import threading
import time
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

# When a packet is lost, the system asks again after 5 seconds. The answer to
# that second question still arrives in time.
MAX_LOOKUP_SECONDS = 6.0
# Nearly all lookups are done within a second. Only a few requests may wait
# longer than that at the same time, so slow name servers never hold all of the
# engine's 40 request threads.
SLOW_AFTER_SECONDS = 1.0
MAX_SLOW_WAITS = 16
# More than there are request threads, so only lookups that were left behind can
# use up all places.
MAX_RUNNING_LOOKUPS = 64

_running: dict[tuple[str, int], Future] = {}
_running_lock = threading.Lock()
_slow_waits = threading.BoundedSemaphore(MAX_SLOW_WAITS)
_end: ContextVar[float] = ContextVar("sleepwalker_lookups_end", default=math.inf)


@contextmanager
def lookups_end_by(end: float) -> Iterator[None]:
    """Let no lookup in this block wait longer than until end (time.monotonic)."""
    token = _end.set(min(end, _end.get()))
    try:
        yield
    finally:
        _end.reset(token)


def look_up(hostname: str, port: int) -> list:
    """The answer of socket.getaddrinfo, or TimeoutError when it takes too long."""
    seconds = min(MAX_LOOKUP_SECONDS, _end.get() - time.monotonic())
    if seconds <= 0:
        raise TimeoutError("No time left for a DNS lookup")
    name = (hostname, port)
    with _running_lock:
        lookup = _running.get(name)
        if lookup is None:
            if len(_running) >= MAX_RUNNING_LOOKUPS:
                raise TimeoutError("Too many DNS lookups are still running")
            lookup = Future()
            threading.Thread(target=_run, args=(name, lookup), name="dns-lookup", daemon=True).start()
            _running[name] = lookup
    try:
        return lookup.result(min(seconds, SLOW_AFTER_SECONDS))
    except TimeoutError:
        if seconds <= SLOW_AFTER_SECONDS or not _slow_waits.acquire(blocking=False):
            raise
    try:
        return lookup.result(seconds - SLOW_AFTER_SECONDS)
    finally:
        _slow_waits.release()


def _run(name: tuple[str, int], lookup: Future) -> None:
    hostname, port = name
    answer, error = [], None
    try:
        answer = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except BaseException as exc:  # goes to whoever asked
        error = exc
    # First, so that whoever asks from now on gets a new lookup.
    with _running_lock:
        del _running[name]
    if error is None:
        lookup.set_result(answer)
    else:
        lookup.set_exception(error)
