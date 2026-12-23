"""Removes provider keys from error text.

Providers and HTTP libraries quote the key they were called with, for example in
"Incorrect API key provided: ..." or "Illegal header value b'Bearer ...'". Error
text is stored, shown to users and agents, and pasted into bug reports, so every
provider error goes through provider_error_text before it is stored, returned
or logged.
"""

from __future__ import annotations

import os
import re
from typing import Any, Iterable, List, Mapping, Optional
from urllib.parse import quote

MAX_ERROR_CHARS = 1000

PROVIDER_KEY_NAMES = (
    "OPENAI_API_KEY",
    "PERPLEXITY_API_KEY",
    "XAI_API_KEY",
    "GEMINI_API_KEY",
)

_REDACTED = "[redacted]"
# Shorter values are not real keys, and could be part of ordinary words.
_MIN_SECRET_CHARS = 8
# Text that starts like a key for this long is the key, cut off or not.
_START_CHARS = 12

_KEY_CHAR = r"[A-Za-z0-9_\-]"
_KEY_CHARS = re.compile(rf"{_KEY_CHAR}*")
# The start of a shortened key and what stands for its hidden part, as in
# sk-ab...yz. The start has a maximum length to keep the search fast.
_START = rf"{_KEY_CHAR}{{1,60}}"
_GAP = r"(?:[*•…]+|\.{2,})"
_KEY_PATTERNS = (
    # OpenAI (also project and admin keys), Perplexity and xAI
    re.compile(rf"(?<![A-Za-z0-9])(?:sk|pplx|xai)-{_KEY_CHAR}{{8,}}"),
    # Google
    re.compile(rf"(?<![A-Za-z0-9])(?:AIza|AQ\.){_KEY_CHAR}{{20,}}"),
    # The same keys, shortened
    re.compile(
        rf"(?<![A-Za-z0-9])(?:(?:sk|pplx|xai)-|AIza|AQ\.)"
        rf"(?:{_START}{_GAP}{_KEY_CHAR}*|{_GAP}{_KEY_CHAR}+)"
    ),
)
_BEARER_PATTERN = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=\-]+", re.IGNORECASE)


def provider_key_values(environ: Optional[Mapping[str, str]] = None) -> List[str]:
    """The provider keys set in environ, for redact_secrets."""
    source = os.environ if environ is None else environ
    return [(source.get(name) or "").strip() for name in PROVIDER_KEY_NAMES]


def redact_secrets(
    text: Any, secrets: Iterable[str] = (), *, max_chars: int = MAX_ERROR_CHARS
) -> str:
    """Error text that is safe to store or show, at most max_chars long.

    secrets are exact values to remove, such as the provider keys this server
    runs with. They are also found when they are cut off, shortened in the
    middle, URL-encoded, or written with escaped line breaks. Anything shaped
    like a provider key or a bearer token is removed too.
    """
    value = "" if text is None else str(text)
    long_enough = {item for item in secrets if item and len(item) >= _MIN_SECRET_CHARS}
    # Longest first, because one value can be a part of another.
    for secret in sorted(long_enough, key=len, reverse=True):
        value = _without(value, secret)
    value = _BEARER_PATTERN.sub(rf"\1 {_REDACTED}", value)
    for pattern in _KEY_PATTERNS:
        value = pattern.sub(_REDACTED, value)
    if len(value) > max_chars:
        value = value[: max_chars - 1].rstrip() + "…"
    return value


def provider_error_text(error: BaseException) -> str:
    """The message of a provider error without the keys this process runs with.

    Also for logs: a traceback would repeat the original message.
    """
    return redact_secrets(str(error) or type(error).__name__, provider_key_values())


def _without(text: str, secret: str) -> str:
    """The text without the secret in any of the forms that errors show it in."""
    encoded = {quote(secret), quote(secret, safe="")}
    encoded |= {re.sub("%..", lambda code: code[0].lower(), form) for form in encoded}
    # Line breaks and other changes can split a key, so its parts count too.
    parts = re.findall(rf"{_KEY_CHAR}{{{_MIN_SECRET_CHARS},}}", secret)
    forms = [secret, repr(secret)[1:-1], *encoded, *parts]
    starts = re.compile("|".join({re.escape(form[:_START_CHARS]) for form in forms}))

    kept = []
    position = 0
    while match := starts.search(text, position):
        start = match.start()
        same = max(
            len(os.path.commonprefix([form, text[start : start + len(form)]])) for form in forms
        )
        kept += [text[position:start], _REDACTED]
        position = _KEY_CHARS.match(text, start + same).end()
    text = "".join(kept) + text[position:]

    for part in parts:
        shortened = re.escape(part[:3]) + rf"{_START}{_GAP}{_KEY_CHAR}*"
        text = re.sub(shortened, _REDACTED, text)
    return text


__all__ = [
    "MAX_ERROR_CHARS",
    "PROVIDER_KEY_NAMES",
    "provider_error_text",
    "provider_key_values",
    "redact_secrets",
]
