"""
Storable text  (storable.py)

Two characters cannot be saved. Postgres rejects NUL in text and jsonb, and a
lone UTF-16 surrogate (half of an emoji pair, which JSON can still carry as an
escape such as "\\ud83d") cannot be encoded as UTF-8, so PostgreSQL, SQLite
and the API's JSON responses all fail on it.

AI answers, citations, error messages and page content come from outside
Sleepwalker. One such character used to stop a result from being saved: a
direct AI Visibility probe was claimed and paid for again, and a saved-test
run was lost. The engine and local mode now clean what they store, and the
AI Visibility parsers clean answers where they are built.

``storable_text`` removes NUL and replaces each lone surrogate with U+FFFD.
Two surrogates that form a pair are joined into the character they encode.
Every other character is kept, including newlines, tabs and the direction
marks right-to-left languages need. ``storable_json`` applies it to every
string in a JSON-like value, dictionary keys included, and returns the value
itself when nothing needs cleaning.
"""

from __future__ import annotations

import re
from typing import Any

_UNSTORABLE = re.compile(r"[\x00\ud800-\udfff]")
_SURROGATE = re.compile(r"[\ud800-\udfff]")


def storable_text(value: str) -> str:
    """The text without NUL, with lone surrogates replaced by U+FFFD."""

    if not _UNSTORABLE.search(value):
        return value
    text = value.replace("\x00", "")
    if _SURROGATE.search(text):
        # A UTF-16 round trip joins surrogate pairs into the characters they
        # encode and turns every surrogate without a partner into U+FFFD.
        text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return text


def storable_json(value: Any) -> Any:
    """A copy of a JSON-like value with every string made storable.

    Dicts, lists and tuples are walked (tuples come back as lists, as JSON
    has no tuples). Other values pass through. When nothing needs cleaning
    the value itself is returned, so the common case copies nothing.
    """

    if isinstance(value, str):
        return storable_text(value)
    if isinstance(value, dict):
        if not _needs_cleaning(value):
            return value
        return {
            (storable_text(key) if isinstance(key, str) else key): storable_json(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        if not _needs_cleaning(value):
            return value
        return [storable_json(item) for item in value]
    return value


def _needs_cleaning(value: Any) -> bool:
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            if _UNSTORABLE.search(current):
                return True
        elif isinstance(current, dict):
            for key, item in current.items():
                if isinstance(key, str) and _UNSTORABLE.search(key):
                    return True
                stack.append(item)
        elif isinstance(current, (list, tuple)):
            stack.extend(current)
    return False


__all__ = ["storable_json", "storable_text"]
