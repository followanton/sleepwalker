"""Contract tests for call_llm_with_retry (MAX_RETRIES = 1).

The policy this pins: one retry for transient provider errors (5xx/429/
timeouts, such as the Gemini 504 at prefill described in ca_utils), an
immediate raise for everything else, and a bounded total of exactly
1 + MAX_RETRIES attempts.
"""

import pytest

from sleepwalker import ca_utils
from sleepwalker.ca_utils import MAX_RETRIES, call_llm_with_retry


class ServerError(Exception):
    """Name-matched by _is_retryable (google-genai's 5xx class)."""


class FakeProviderError(Exception):
    def __init__(self, code):
        super().__init__(f"provider status {code}")
        self.code = code


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Retries back off for seconds in production; never in tests."""
    monkeypatch.setattr(ca_utils.time, "sleep", lambda _s: None)


def test_success_first_try_calls_once():
    calls = []

    def fn():
        calls.append(1)
        return "ok"

    assert call_llm_with_retry(fn, label="test") == "ok"
    assert len(calls) == 1


def test_server_error_retries_once_and_recovers():
    calls = []

    def fn():
        calls.append(1)
        if len(calls) == 1:
            raise ServerError("504 DEADLINE_EXCEEDED at prefill")
        return "rescued"

    assert call_llm_with_retry(fn, label="test") == "rescued"
    assert len(calls) == 2


def test_status_code_504_is_retryable():
    calls = []

    def fn():
        calls.append(1)
        if len(calls) == 1:
            raise FakeProviderError(504)
        return "rescued"

    assert call_llm_with_retry(fn, label="test") == "rescued"
    assert len(calls) == 2


def test_non_retryable_raises_immediately():
    calls = []

    def fn():
        calls.append(1)
        raise ValueError("bad request shape")

    with pytest.raises(ValueError):
        call_llm_with_retry(fn, label="test")
    assert len(calls) == 1


def test_retries_are_bounded():
    calls = []

    def fn():
        calls.append(1)
        raise ServerError("sustained outage")

    with pytest.raises(ServerError):
        call_llm_with_retry(fn, label="test")
    assert MAX_RETRIES == 1
    assert len(calls) == 2
