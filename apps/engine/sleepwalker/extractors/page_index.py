"""One parse and one walk over a page, shared by all extractors.

PageIndex lists every tag in document order together with the range of tags
and strings inside it. The text of an element is a slice of one list, so
elements that wrap each other hundreds of times do not make an extractor read
(or copy) the same text again, and parts of the page can be skipped without
removing them from the tree. Both used to take quadratic time and memory.
"""

from typing import Iterator, List, Optional

from bs4 import BeautifulSoup
from bs4.element import CData, NavigableString, Tag

from .limits import MAX_REL_CHARS, join_clipped, limit_html

# The text types Tag.get_text() returns. Scripts, styles, templates, comments
# and ruby annotations have types of their own.
_VISIBLE_TEXT_TYPES = (NavigableString, CData)


class PageIndex:
    """Tags of a page in document order, with the content range of each."""

    def __init__(self, soup: BeautifulSoup):
        self.soup = soup
        self.tags: List[Tag] = []
        # tags[i + 1 : tag_end[i]] are inside tags[i].
        self.tag_end: List[int] = []
        # Visible text, stripped, without empty strings.
        self.strings: List[str] = []
        # strings[string_start[i] : string_end[i]] are inside tags[i].
        self.string_start: List[int] = []
        self.string_end: List[int] = []
        self._walk()

    def _walk(self) -> None:
        # An explicit stack, because pages can nest deeper than Python recursion.
        open_tags: List[int] = []
        contents: List[Iterator] = [iter(self.soup.contents)]
        while contents:
            for node in contents[-1]:
                if isinstance(node, Tag):
                    open_tags.append(len(self.tags))
                    self.tags.append(node)
                    self.tag_end.append(0)
                    self.string_start.append(len(self.strings))
                    self.string_end.append(0)
                    contents.append(iter(node.contents))
                    break
                if type(node) in _VISIBLE_TEXT_TYPES:
                    text = node.strip()
                    if text:
                        self.strings.append(text)
            else:
                contents.pop()
                if open_tags:
                    position = open_tags.pop()
                    self.tag_end[position] = len(self.tags)
                    self.string_end[position] = len(self.strings)

    def positions(self, *names: str) -> List[int]:
        """Positions of all tags with one of these names, in document order."""
        return [index for index, tag in enumerate(self.tags) if tag.name in names]

    def first(self, name: str) -> Optional[int]:
        """Position of the first tag with this name."""
        for index, tag in enumerate(self.tags):
            if tag.name == name:
                return index
        return None

    def is_inside(self, position: int, outer: Optional[int]) -> bool:
        return outer is not None and outer < position < self.tag_end[outer]

    def text(self, position: int, separator: str, max_chars: int) -> str:
        """Tag.get_text(separator, strip=True) of one tag, cut at max_chars."""
        return join_clipped(
            self.strings,
            self.string_start[position],
            self.string_end[position],
            separator,
            max_chars,
        )

    def free(self) -> None:
        """Take the tree apart now instead of at some later garbage collection."""
        self.tags = []
        self.strings = []
        self.soup.decompose()


def rel_tokens(value: Optional[str]) -> List[str]:
    """Lower-case words of a rel attribute."""
    return (value or "")[:MAX_REL_CHARS].lower().split()


def parse_html(html: str) -> Optional[BeautifulSoup]:
    """Parse untrusted HTML within the size limits.

    lxml only: Python's html.parser takes quadratic time on some malformed
    input (for example "<meta<meta<meta..."), so it is never used as a
    fallback for untrusted markup.
    """
    try:
        # Without this option every class name on the page becomes a string of
        # its own, which multiplies the memory of long class attributes.
        return BeautifulSoup(limit_html(html), "lxml", multi_valued_attributes=None)
    except Exception:
        return None


def parse_page(html: Optional[str]) -> Optional[PageIndex]:
    """Parse a page once for all extractors. Returns None when there is no page."""
    if not html or not isinstance(html, str):
        return None
    soup = parse_html(html)
    return None if soup is None else PageIndex(soup)
