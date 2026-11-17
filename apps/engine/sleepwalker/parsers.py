from typing import Optional
import re

try:
    from bs4 import BeautifulSoup  # type: ignore
except Exception:  # pragma: no cover
    BeautifulSoup = None  # type: ignore

from .extractors.normalize import _clean_robots_value

# Canonical and robots signals live in the document head, so these
# helpers only look at the start of the page. Fetched bodies can be up to
# 24 MB; scanning or re-parsing all of that for head tags only costs time.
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


# Raw page HTML is parsed with lxml only. Python's html.parser takes
# quadratic time on some malformed input (for example "<meta<meta<meta..."),
# so it is never used as a fallback for untrusted markup.
def _parse(html: str):
    if BeautifulSoup is None:
        return None
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return None


def extract_canonical(html: str) -> Optional[str]:
    if not html:
        return None
    html = _head_slice(html)
    # Prefer the HTML parser for robust parsing
    soup = _parse(html)
    if soup is not None:
        link_tag = soup.find(
            "link",
            rel=lambda x: x
            and "canonical"
            in [t.lower() for t in (x if isinstance(x, list) else [x])],
        )
        if link_tag and link_tag.get("href"):
            return link_tag.get("href").strip()
    # Fallback to a regex scan
    for tag in RE_TAG_LINK.findall(html):
        mrel = RE_ATTR_REL.search(tag)
        if not mrel:
            continue
        rel_val = mrel.group(2).lower()
        rel_tokens = {t.strip() for t in rel_val.split() if t.strip()}
        if "canonical" in rel_tokens:
            mhref = RE_ATTR_HREF.search(tag)
            if mhref:
                return mhref.group(2).strip()
    return None


def extract_meta_robots(html: str) -> Optional[str]:
    if not html:
        return None
    html = _head_slice(html)
    soup = _parse(html)
    if soup is not None:
        head = soup.head if hasattr(soup, "head") else None
        if head is not None:
            tag = head.find(
                "meta",
                attrs={"name": lambda v: v and v.strip().lower() == "robots"},
            )
            if tag and tag.get("content"):
                return _clean_robots_value(tag.get("content"))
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
