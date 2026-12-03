"""Keep secrets out of everything the suite prints.

Two layers:

- Known values. Provider keys, Supabase keys, shared secrets and the
  credentials the stack tests create (passwords, access tokens, API keys, MCP
  tokens) are registered here as soon as the suite reads or creates them.
- Key-like patterns. Anything that looks like a provider key, a Sleepwalker
  key or token, a JWT or a long hex secret is masked even when it was never
  registered.

mask() applies both. conftest.py runs every test report through it, and the
helpers use it for assertion messages and for server logs they print.
"""

from __future__ import annotations

import re
import threading
from typing import Any

REDACTED = "[redacted]"

# Shorter values are too likely to match ordinary text.
_MIN_KNOWN_LENGTH = 8

_known: set[str] = set()
_lock = threading.Lock()

_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI, Perplexity and xAI keys.
    re.compile(r"\b(?:sk|pplx|xai)-[A-Za-z0-9_\-]{12,}"),
    # Google API keys.
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),
    # Sleepwalker API keys and MCP tokens.
    re.compile(r"\bsw_(?:api|mcp)_live_[A-Za-z0-9_\-]{4,}"),
    # Supabase publishable and secret keys.
    re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_\-]{8,}"),
    # JSON Web Tokens, such as Supabase access tokens and the anon and service role keys.
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    # Shared secrets made with "openssl rand -hex 32", and other long hex strings.
    re.compile(r"\b[0-9a-fA-F]{40,}\b"),
    # Bearer header values.
    re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/\-]{12,}=*"),
    # Assignments such as api_key=..., "secret": "...", password: ...
    re.compile(
        r"(?i)\b((?:api[_-]?key|secret|password|access[_-]?token|refresh[_-]?token)"
        r"[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&}]{8,}"
    ),
)


# pytest shortens long values in assertion messages to "head...tail", which
# hides a secret from an exact match but still shows its two ends. Each
# ellipsis is checked with the token-like text on either side of it.
_ELLIPSIS = re.compile(r"\.\.\.|…")
_FRAGMENT_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.:/+=~")
_KEY_PREFIX = re.compile(r"\b(?:sk-|pplx-|xai-|AIza|sw_api_live_|sw_mcp_live_|sb_secret_|sb_publishable_|eyJ)")
_MIN_FRAGMENT = 4
_MAX_FRAGMENT = 96


def _secret_head(head: str, known: list[str]) -> bool:
    """Whether head ends with the start of a secret or of a key-like value."""

    head = head[-_MAX_FRAGMENT:]
    if _KEY_PREFIX.search(head):
        return True
    for size in range(len(head), _MIN_FRAGMENT - 1, -1):
        ending = head[-size:]
        if any(secret.startswith(ending) for secret in known):
            return True
    return False


def _secret_tail(tail: str, known: list[str]) -> bool:
    """Whether tail starts with the end of a secret."""

    tail = tail[:_MAX_FRAGMENT]
    for size in range(len(tail), _MIN_FRAGMENT - 1, -1):
        start = tail[:size]
        if any(secret.endswith(start) for secret in known):
            return True
    return False


def _mask_truncated(text: str, known: list[str]) -> str:
    pieces: list[str] = []
    position = 0
    for match in _ELLIPSIS.finditer(text):
        start, end = match.span()
        if start < position:
            continue
        head_start = start
        while head_start > position and text[head_start - 1] in _FRAGMENT_CHARS:
            head_start -= 1
        tail_end = end
        while tail_end < len(text) and text[tail_end] in _FRAGMENT_CHARS:
            tail_end += 1
        head, tail = text[head_start:start], text[end:tail_end]
        if _secret_head(head, known) or _secret_tail(tail, known):
            pieces.append(text[position:head_start])
            pieces.append(REDACTED)
            position = tail_end
    pieces.append(text[position:])
    return "".join(pieces)


def register(value: Any) -> None:
    """Mask this exact value in everything the suite prints from now on."""

    text = "" if value is None else str(value).strip()
    if len(text) >= _MIN_KNOWN_LENGTH:
        with _lock:
            _known.add(text)


def register_all(values: Any) -> None:
    for value in values:
        register(value)


def mask(text: Any) -> str:
    """Return text with registered values and key-like strings replaced."""

    result = "" if text is None else str(text)
    if not result:
        return result
    with _lock:
        known = sorted(_known, key=len, reverse=True)
    for value in known:
        if value in result:
            result = result.replace(value, REDACTED)
    result = _mask_truncated(result, known)
    for pattern in _PATTERNS:
        if pattern.groups:
            result = pattern.sub(lambda match: match.group(1) + REDACTED, result)
        else:
            result = pattern.sub(REDACTED, result)
    return result


def contains_known_secret(text: Any) -> bool:
    """Whether text holds one of the registered values."""

    value = "" if text is None else str(text)
    with _lock:
        return any(secret in value for secret in _known)


def tail(text: str, *, max_chars: int = 6000) -> str:
    """The masked end of a long log, for failure messages."""

    masked = mask(text)
    if len(masked) <= max_chars:
        return masked
    return "[...]\n" + masked[-max_chars:]
