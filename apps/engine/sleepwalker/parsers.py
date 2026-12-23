from typing import Optional
import re

from bs4 import BeautifulSoup

from .extractors.limits import MAX_META_VALUE_CHARS, clip
from .extractors.normalize import _clean_robots_value
from .extractors.page_index import parse_html, rel_tokens

# Canonical and robots signals live in the document head, so the text scans
# below only look at the start of the page. Fetched bodies can be up to 5 MB;
# scanning all of that for head tags only costs time.
MAX_HEAD_SCAN_CHARS = 2 * 1024 * 1024

# Tag patterns are bounded and stop at "<": every match attempt starts at a
# "<meta"/"<link" and ends at the next "<" or after a fixed number of
# characters, so a scan stays linear in the input size even for crafted input
# such as "<meta<meta<meta..." without any ">".
_MAX_TAG_CHARS = 8192
RE_TAG_LINK = re.compile(r"<link\b[^<>]{0,%d}>" % _MAX_TAG_CHARS, re.IGNORECASE)
RE_TAG_META = re.compile(r"<meta\b[^<>]{0,%d}>" % _MAX_TAG_CHARS, re.IGNORECASE)
RE_ATTR_REL = re.compile(r"\brel\s*=\s*([\"\'])(.*?)\1", re.IGNORECASE)
RE_ATTR_HREF = re.compile(r"\bhref\s*=\s*([\"\'])(.*?)\1", re.IGNORECASE)
RE_ATTR_NAME = re.compile(r"\bname\s*=\s*([\"\'])(.*?)\1", re.IGNORECASE)
RE_ATTR_CONTENT = re.compile(r"\bcontent\s*=\s*([\"\'])(.*?)\1", re.IGNORECASE)


def _head_slice(html: str) -> str:
    return html[:MAX_HEAD_SCAN_CHARS]


def extract_canonical(
    html: str, soup: Optional[BeautifulSoup] = None
) -> Optional[str]:
    """URL of the canonical link. soup is the parsed page, if there is one already."""
    if not html:
        return None
    html = _head_slice(html)
    # Prefer the HTML parser for robust parsing
    if soup is None:
        soup = parse_html(html)
    if soup is not None:
        link_tag = soup.find("link", rel=lambda value: "canonical" in rel_tokens(value))
        if link_tag and link_tag.get("href"):
            return clip(link_tag.get("href").strip(), MAX_META_VALUE_CHARS)
    # Fallback to a regex scan
    for tag in RE_TAG_LINK.findall(html):
        mrel = RE_ATTR_REL.search(tag)
        if not mrel:
            continue
        if "canonical" in rel_tokens(mrel.group(2)):
            mhref = RE_ATTR_HREF.search(tag)
            if mhref:
                return mhref.group(2).strip()
    return None


def extract_meta_robots(
    html: str, soup: Optional[BeautifulSoup] = None
) -> Optional[str]:
    """Cleaned robots directives. soup is the parsed page, if there is one already."""
    if not html:
        return None
    html = _head_slice(html)
    if soup is None:
        soup = parse_html(html)
    if soup is not None:
        head = soup.head if hasattr(soup, "head") else None
        if head is not None:
            tag = head.find(
                "meta",
                attrs={"name": lambda v: v and v.strip().lower() == "robots"},
            )
            if tag and tag.get("content"):
                return _clean_robots_value(clip(tag.get("content"), MAX_META_VALUE_CHARS))
        return None
    for tag in RE_TAG_META.findall(html):
        mname = RE_ATTR_NAME.search(tag)
        if not mname:
            continue
        if mname.group(2).strip().lower() != "robots":
            continue
        mcontent = RE_ATTR_CONTENT.search(tag)
        if mcontent:
            return _clean_robots_value(mcontent.group(2))
    return None


def extract_meta_by_name(html: Optional[str], name: str) -> Optional[str]:
    """Return the raw content of the first <meta name="..."> tag, as written in the HTML."""
    if not html:
        return None
    for tag in RE_TAG_META.findall(_head_slice(html)):
        mname = RE_ATTR_NAME.search(tag)
        if not mname:
            continue
        if mname.group(2).strip().lower() != name.lower():
            continue
        mcontent = RE_ATTR_CONTENT.search(tag)
        if mcontent:
            return mcontent.group(2).strip()
    return None
