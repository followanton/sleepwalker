"""Keeps provider keys out of the log.

Provider errors can quote a key (some providers put it in the request URL), and a log
keeps exception messages and tracebacks.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping, Sequence
from typing import Optional

from sleepwalker.redaction import provider_key_values, redact_secrets

# The root logger, and the web server's loggers with handlers of their own.
_LOGGERS = ("", "uvicorn", "uvicorn.access")


class _MaskingFormatter(logging.Formatter):
    """Formats a record with another formatter, then masks key-like text in the result."""

    def __init__(self, formatter: logging.Formatter, secrets: Sequence[str]) -> None:
        super().__init__()
        self._formatter = formatter
        self._secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(self._formatter.format(record), self._secrets, max_chars=sys.maxsize)


def mask_keys_in_logs(environ: Optional[Mapping[str, str]] = None) -> None:
    """From now on, mask the provider keys and anything shaped like a key in every log line."""

    secrets = provider_key_values(environ)
    for name in _LOGGERS:
        for handler in logging.getLogger(name).handlers:
            if not isinstance(handler.formatter, _MaskingFormatter):
                handler.setFormatter(_MaskingFormatter(handler.formatter or logging.Formatter(), secrets))
