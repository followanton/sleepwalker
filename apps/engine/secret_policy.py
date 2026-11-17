"""Startup checks for shared secrets read from the environment.

A self-hosted install must never run with an empty, short or copied
placeholder secret: whoever guesses it can act as the scheduler, the worker
or the MCP server. Services read their secrets through these helpers at
startup and refuse to start when a value is weak.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

MIN_SECRET_LENGTH = 32

GENERATE_HINT = "Generate one with: openssl rand -hex 32"

# Fragments that show up in example files and docs. Matching is
# case-insensitive, so a placeholder padded to the minimum length still fails.
_PLACEHOLDER_MARKERS = (
    "replace",
    "changeme",
    "change-me",
    "change_me",
    "placeholder",
    "example",
    "your-secret",
    "your_secret",
    "secret-here",
    "generate",
    "xxxxxxxx",
)

_MIN_DISTINCT_CHARACTERS = 8


class WeakSecretError(RuntimeError):
    """Raised when a shared secret is missing (but required) or too weak to use."""


def secret_problem(value: str) -> str | None:
    """Return why ``value`` is unusable as a shared secret, or None when it is fine."""
    if len(value) < MIN_SECRET_LENGTH:
        return f"must be at least {MIN_SECRET_LENGTH} characters"
    lowered = value.lower()
    for marker in _PLACEHOLDER_MARKERS:
        if marker in lowered:
            return "looks like a placeholder from an example file"
    if len(set(value)) < _MIN_DISTINCT_CHARACTERS:
        return "is not random enough"
    return None


def optional_strong_secret(name: str, environ: Mapping[str, str] | None = None) -> str | None:
    """Read an optional secret. Unset or blank means the feature stays off.

    A value that is set but weak raises WeakSecretError, so the service stops
    instead of running with a guessable secret.
    """
    env = os.environ if environ is None else environ
    raw = env.get(name)
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        return None
    problem = secret_problem(value)
    if problem:
        raise WeakSecretError(f"{name} {problem}. {GENERATE_HINT}")
    return value


def require_strong_secret(name: str, environ: Mapping[str, str] | None = None) -> str:
    """Read a required secret. Raise WeakSecretError when it is missing or weak."""
    value = optional_strong_secret(name, environ)
    if value is None:
        raise WeakSecretError(f"{name} is not set. {GENERATE_HINT}")
    return value
