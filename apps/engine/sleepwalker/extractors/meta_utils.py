import re
from typing import Dict, Optional

from .limits import MAX_META_VALUE_CHARS, clip
from .page_index import PageIndex

_CHARSET_RE = re.compile(r"charset=([^;\s]+)", re.IGNORECASE)


def extract_standard_meta(page: Optional[PageIndex]) -> Dict[str, Optional[str]]:
    """Extract standard meta tags (title, description, viewport, charset)."""
    values: Dict[str, Optional[str]] = {
        "title": None,
        "description": None,
        "viewport": None,
        "charset": None,
    }
    if page is None:
        return values

    title_position = page.first("title")
    if title_position is not None:
        # None when the title holds more than one piece of text.
        title = page.tags[title_position].string
        if title:
            values["title"] = title.strip()

    metas = [page.tags[position] for position in page.positions("meta")]

    def first_content(attribute: str, value: str) -> str:
        for tag in metas:
            if tag.get(attribute) == value:
                return tag.get("content") or ""
        return ""

    for name in ("description", "viewport"):
        content = first_content("name", name)
        if content:
            values[name] = content.strip()

    charsets = [tag.get("charset") for tag in metas if tag.get("charset") is not None]
    if charsets:
        values["charset"] = charsets[0].strip() or None
    else:
        # Older pages declare it as <meta http-equiv="Content-Type" content="...">
        match = _CHARSET_RE.search(first_content("http-equiv", "Content-Type"))
        if match:
            values["charset"] = match.group(1).strip()

    return {
        key: clip(value, MAX_META_VALUE_CHARS) if value else value
        for key, value in values.items()
    }
