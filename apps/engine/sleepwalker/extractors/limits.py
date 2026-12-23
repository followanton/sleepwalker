"""Size limits for page extraction.

Whoever runs a page decides what is in it, so everything read from it has a
fixed maximum. The limits are far above what real pages contain. A page over a
limit is still analyzed: the part above the limit is ignored, and text that was
cut ends with "…".
"""

from typing import Sequence

# Google's crawler reads only the first 2 MB of an HTML file, and nearly all
# pages are far below 1 MB. 5 MB leaves room for pages that carry a lot of
# inline data, and keeps the memory of one parsed page near 150 MB.
MAX_HTML_CHARS = 5 * 1024 * 1024
# Every tag becomes a Python object, so many tiny tags cost more than a long
# text. Lighthouse already calls 1,400 elements too many; this allows about
# 50,000 (each has a start and an end tag).
MAX_HTML_TAGS = 100_000

# Title, description, canonical, robots, Open Graph and other meta values.
MAX_META_VALUE_CHARS = 10_000
MAX_META_NAME_CHARS = 200
# Entries kept per group (Open Graph, Twitter cards, directives).
MAX_META_ENTRIES = 1_000

MAX_HEADINGS = 2_000
MAX_HEADING_CHARS = 1_000
# Counted separately for <a> and <img>.
MAX_LINKS = 10_000
MAX_LINK_TEXT_CHARS = 1_000
MAX_REL_CHARS = 1_000
MAX_HREFLANG_LINKS = 1_000
MAX_HEAD_SCRIPTS = 1_000
# Blocks can contain other blocks (a list item with paragraphs), and each one
# repeats the text inside it. This is the total over all blocks of a page.
MAX_BODY_TEXT_CHARS = 2_000_000

_CUT_MARK = "…"


def clip(text: str, max_chars: int) -> str:
    """Return text with at most max_chars characters, marked when it was cut."""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - len(_CUT_MARK)].rstrip() + _CUT_MARK


def join_clipped(
    strings: Sequence[str], start: int, end: int, separator: str, max_chars: int
) -> str:
    """Join strings[start:end], cut at max_chars, without building the full text."""
    parts = []
    length = 0
    for index in range(start, end):
        if length > max_chars:
            break
        if parts:
            length += len(separator)
        part = strings[index][: max_chars + 1]
        parts.append(part)
        length += len(part)
    return clip(separator.join(parts), max_chars)


def limit_html(html: str) -> str:
    """Cut a page that is larger, or has more tags, than the parsers may see."""
    html = html[:MAX_HTML_CHARS]
    if html.count("<") <= MAX_HTML_TAGS:
        return html
    position = -1
    for _ in range(MAX_HTML_TAGS + 1):
        position = html.find("<", position + 1)
    return html[:position]
