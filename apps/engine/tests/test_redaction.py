"""Provider keys never show up in error text. All keys here are made up."""

import time
from urllib.parse import quote

import pytest

from sleepwalker import redaction
from sleepwalker.redaction import (
    provider_error_text,
    provider_key_values,
    redact_secrets,
)

KEY = "sk-proj-MadeUp0123456789abcdefghij_MadeUp-ZZZZ"
KEY_WITH_BREAK = "AIzaMadeUp0123456789\nabcdefghijMadeUp-ZZZZ"
# Not the shape of any provider key, so it is only found because it is configured.
ODD_KEY = "gateway-token/with+odd=chars 0123456789abcdef"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        (f"Incorrect API key provided: {KEY}.", KEY),
        (f"POST https://api.example/v1?key={KEY}&x=1 failed", KEY),
        (f"cut off: {KEY[:20]}", KEY),
        (f"cut off: {KEY[:20]}…", KEY),
        (f"wrapped: {KEY[:22]}\n  {KEY[22:]}", f"{KEY[:22]}\n{KEY[22:]}"),
        (f"Illegal header value {KEY_WITH_BREAK.encode()!r}", KEY_WITH_BREAK),
        (f"Illegal header value {KEY_WITH_BREAK!r}", KEY_WITH_BREAK),
        (f"?key={quote(KEY_WITH_BREAK)}", KEY_WITH_BREAK),
        (f"token {ODD_KEY} refused", ODD_KEY),
        (f"?token={quote(ODD_KEY)}", ODD_KEY),
        (f"?token={quote(ODD_KEY, safe='').lower()}", ODD_KEY),
        (f"token {ODD_KEY[:20]}… refused", ODD_KEY),
        (f"token {ODD_KEY[:30]}", ODD_KEY),
        (f"?token={quote(ODD_KEY, safe='')[:26]}", ODD_KEY),
        ("token gate****cdef refused", ODD_KEY),
        ("token gateway-t...cdef refused", ODD_KEY),
    ],
)
def test_configured_key_is_removed_in_every_form(text, secret):
    redacted = redact_secrets(text, [secret])
    assert "[redacted]" in redacted
    for visible in ("MadeUp", "0123", "abcdef", "ZZZZ", "cdef", "odd"):
        assert visible not in redacted


@pytest.mark.parametrize(
    "key",
    [
        KEY,
        "sk-MadeUp0123456789",
        "pplx-MadeUp0123456789",
        "xai-MadeUp0123456789",
        "AIzaMadeUp0123456789abcdefghij",
        "AQ.MadeUp0123456789abcdefghij",
        "sk-proj-****************ZZZZ",
        "sk-Made...ZZZZ",
        "sk-...ZZZZ",
        "pplx-Made…ZZZZ",
        "AIza••••ZZZZ",
    ],
)
def test_anything_shaped_like_a_provider_key_is_removed(key):
    assert redact_secrets(f"key={key}, please check") == "key=[redacted], please check"


def test_bearer_tokens_are_removed():
    assert redact_secrets("authorization: bearer abc.def-ghi=") == "authorization: bearer [redacted]"


def test_ordinary_text_stays():
    text = "task-1234567890 risk-assessment-tool sk-short. Keys start with sk-... or AIza... (FAQ...)"
    assert redact_secrets(text, ["short", "", None]) == text
    assert redact_secrets(None) == ""


def test_key_that_is_part_of_another_key():
    short, long = "made-up-key", "made-up-key-0123456789"
    assert redact_secrets(f"{long} {short}", [short, long]) == "[redacted] [redacted]"


def test_text_is_cut_after_the_keys_are_gone():
    text = redact_secrets("x" * (redaction.MAX_ERROR_CHARS - 5) + KEY, [KEY])
    assert len(text) == redaction.MAX_ERROR_CHARS and text.endswith("x[red…")
    assert len(redact_secrets("x" * 5000, max_chars=6000)) == 5000


@pytest.mark.parametrize("unit", ["sk-p", "sk-", "AIza", "Bearer ", KEY, "sk-a..", "a"])
def test_long_text_is_searched_quickly(unit):
    start = time.perf_counter()
    redact_secrets(unit * (1_000_000 // len(unit)), [KEY, ODD_KEY], max_chars=10**9)
    assert time.perf_counter() - start < 2.0


def test_provider_error_text_uses_the_configured_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", f" {ODD_KEY} ")
    assert provider_key_values() == ["", "", "", ODD_KEY]
    assert provider_error_text(ValueError(f"bad key {ODD_KEY}")) == "bad key [redacted]"
    # Some errors have no message at all.
    assert provider_error_text(TimeoutError()) == "TimeoutError"
