"""Sleepwalker core library: page fetching, extraction and AI analysis.

process_url (static page extraction) is loaded on first use, so importing a
submodule such as sleepwalker.actions does not load the HTML parsing stack.
"""

from typing import Any

from .version import __version__

__all__ = ["process_url", "__version__"]


def __getattr__(name: str) -> Any:
    if name == "process_url":
        from .core import process_url

        return process_url
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
