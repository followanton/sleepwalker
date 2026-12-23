from typing import Any, Dict, List, Optional

from .limits import MAX_HEADING_CHARS, MAX_HEADINGS, MAX_META_VALUE_CHARS, clip
from .page_index import PageIndex

_HEADING_LEVELS = ("h1", "h2", "h3", "h4", "h5", "h6")

# Extended legacy/common keys (case-insensitive lookups)
_EXTENDED_KEYS = (
    "revisit-after",
    "author",
    "copyright",
    "language",
    "subject",
    "rating",
    "coverage",
    "distribution",
    "pagekey",
    "generator",
    # verification extras
    "facebook-domain-verification",
    "p:domain_verify",
)


def _first_meta_values(page: PageIndex) -> Dict[str, Optional[str]]:
    """Content of the first <meta name="..."> per wanted name, None when it is empty."""
    wanted = {"description", "keywords", *_EXTENDED_KEYS}
    values: Dict[str, Optional[str]] = {}
    for position in page.positions("meta"):
        tag = page.tags[position]
        key = (tag.get("name") or "").lower()
        if key in wanted and key not in values:
            content = (tag.get("content") or "").strip()
            values[key] = clip(content, MAX_META_VALUE_CHARS) or None
    return values


def _headings(page: PageIndex) -> Dict[str, List[str]]:
    headings: Dict[str, List[str]] = {level: [] for level in _HEADING_LEVELS}
    for position in page.positions(*_HEADING_LEVELS)[:MAX_HEADINGS]:
        text = page.text(position, " ", MAX_HEADING_CHARS)
        headings[page.tags[position].name].append(text)
    return headings


def extract_metacontent(page: PageIndex) -> Dict[str, Any]:
    """
    Extract meta title/description/keywords and heading tags (H1..H6), plus common legacy keys.
    Returns a dict with keys: title, description, keywords, h1..h6, and additional meta keys.
    Title/description/keywords are string or None; headings are arrays of strings.
    Additional meta keys are raw strings or None.
    """
    title_position = page.first("title")
    title: Optional[str] = None
    if title_position is not None:
        title = page.text(title_position, "", MAX_META_VALUE_CHARS)

    values = _first_meta_values(page)
    return {
        "title": title,
        "description": values.get("description"),
        "keywords": values.get("keywords"),
        **{key: values.get(key) for key in _EXTENDED_KEYS},
        **_headings(page),
    }
