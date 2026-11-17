"""Short UI label helpers for Content Intelligence results.

These helpers do not try to infer meaning from long recommendations. They only
sanitize/limit labels that the AI model explicitly generated for dashboard use.
"""

from __future__ import annotations

import re
from typing import Any, Optional


_WHITESPACE_RE = re.compile(r"\s+")
_EDGE_PUNCT_RE = re.compile(r"^[\s\-\u2013\u2014:;,.!?]+|[\s\-\u2013\u2014:;,.!?]+$")


def sanitize_short_label(value: Any, *, max_words: int = 8, max_chars: int = 96) -> Optional[str]:
    """Return a compact AI-provided label, or None when unusable.

    This is intentionally conservative: it normalizes whitespace, removes edge
    punctuation, deduplicates adjacent repeated words, and enforces a hard word
    and character cap. It does not generate labels from long prose.
    """
    if not isinstance(value, str):
        return None

    cleaned = _EDGE_PUNCT_RE.sub("", _WHITESPACE_RE.sub(" ", value).strip())
    if not cleaned:
        return None

    words = cleaned.split(" ")
    deduped: list[str] = []
    previous = ""
    for word in words:
        normalized = re.sub(r"[^\w]+", "", word).lower()
        if normalized and normalized == previous:
            continue
        deduped.append(word)
        previous = normalized

    label = " ".join(deduped[:max_words]).strip()
    if len(label) > max_chars:
        label = label[:max_chars].rsplit(" ", 1)[0].strip() or label[:max_chars].strip()
    return label or None


def sanitize_label_list(value: Any, *, limit: int = 3, max_words: int = 8) -> list[str]:
    """Sanitize a list of AI-provided dashboard labels."""
    if not isinstance(value, list):
        return []
    labels: list[str] = []
    for item in value[:limit]:
        label = sanitize_short_label(item, max_words=max_words)
        labels.append(label or "")
    return labels