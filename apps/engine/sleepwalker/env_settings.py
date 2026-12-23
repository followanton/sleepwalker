"""Settings from the environment.

A setting that is present but empty counts as not set: that is what a line of
.env.example without a value leaves behind.
"""

import os


def env_text(name: str, default: str) -> str:
    return (os.environ.get(name) or "").strip() or default


def env_int(name: str, default: int) -> int:
    value = env_text(name, "")
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
