import re
from itertools import accumulate
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit, urlunsplit

from .limits import (
    MAX_BODY_TEXT_CHARS,
    MAX_HREFLANG_LINKS,
    MAX_LINK_TEXT_CHARS,
    MAX_LINKS,
    MAX_META_ENTRIES,
    MAX_META_NAME_CHARS,
    MAX_META_VALUE_CHARS,
    clip,
    join_clipped,
)
from .meta_directives import extract_meta_directives
from .metacontent import extract_metacontent
from .page_index import PageIndex, parse_page, rel_tokens
from .scripts import extract_scripts

# Parts of the page that are not its main content.
_NOISE_TAGS = frozenset([
    "script", "style", "noscript", "nav", "footer", "aside",
    "header", "iframe", "svg", "form",
])
# Semantic blocks that preserve paragraph boundaries in the body text.
_BLOCK_TAGS = frozenset([
    "p", "h1", "h2", "h3", "h4", "h5", "h6",
    "li", "blockquote", "figcaption", "td",
])


def empty_page_data() -> Dict[str, Any]:
    """What extract_all_with_shared_parser returns when there is no page to read."""
    return {
        "open_graph": {},
        "twitter_cards": {},
        "metacontent": {},
        "meta_directives": {},
        "links": {"a": [], "img": []},
        "hreflang": {"links": [], "by_code": {}},
        "scripts": {"head_scripts": [], "summary": {}},
        "body_text": {"body_text": "", "word_count": 0},
    }


def extract_all_with_shared_parser(
    html: Optional[str],
    base_url: Optional[str] = None,
    page: Optional[PageIndex] = None,
) -> Dict[str, Any]:
    """
    Extract all HTML-based data using a single shared parser.
    The HTML is parsed once and the tree is shared by every extractor.

    A caller that already parsed the page passes it as page. It cannot be used
    after this call: the tree of a large page takes much memory, so it is freed
    at once.

    Returns a dict with all extracted data:
    - open_graph: Open Graph meta tags
    - twitter_cards: Twitter Card meta tags
    - metacontent: Standard meta tags
    - meta_directives: Meta directives (robots, googlebot, etc.)
    - links: All links with analysis
    - hreflang: Hreflang links and analysis
    - scripts: Script tags in the head
    - body_text: Main text of the page, feeds the Content Analysis pipeline
    """
    page = page or parse_page(html)
    if page is None:
        return empty_page_data()

    result = {
        "open_graph": _extract_open_graph(page),
        "twitter_cards": _extract_twitter_cards(page),
        "metacontent": extract_metacontent(page),
        "meta_directives": extract_meta_directives(page),
        "links": _extract_links(page, base_url or ""),
        "hreflang": _extract_hreflang(page, base_url or ""),
        "scripts": extract_scripts(page, base_url or ""),
        "body_text": _extract_body_text(page),
    }
    page.free()
    return result


def _single_or_list(values: Dict[str, List[str]]) -> Dict[str, Any]:
    """Convert single-item lists to strings."""
    return {k: vals[0] if len(vals) == 1 else vals for k, vals in values.items()}


def _extract_open_graph(page: PageIndex) -> Dict[str, Any]:
    """Extract Open Graph data (<meta property="og:...">)."""
    items: Dict[str, List[str]] = {}
    entries = 0
    for position in page.positions("meta"):
        tag = page.tags[position]
        key = (tag.get("property") or "")[:MAX_META_NAME_CHARS]
        if not key.lower().startswith("og:"):
            continue
        entries += 1
        if entries > MAX_META_ENTRIES:
            break
        content = (tag.get("content") or "").strip()
        items.setdefault(key, []).append(clip(content, MAX_META_VALUE_CHARS))
    return _single_or_list(items)


def _extract_twitter_cards(page: PageIndex) -> Dict[str, Any]:
    """Extract Twitter Cards data from meta property or name attributes."""
    items: Dict[str, List[str]] = {}
    entries = 0
    for position in page.positions("meta"):
        tag = page.tags[position]
        key = None
        for attribute in ("property", "name"):
            value = (tag.get(attribute) or "")[:MAX_META_NAME_CHARS]
            if value.lower().startswith("twitter:"):
                key = value
                break
        content = (tag.get("content") or "").strip()
        if not key or not content:
            continue
        entries += 1
        if entries > MAX_META_ENTRIES:
            break
        items.setdefault(key, []).append(clip(content, MAX_META_VALUE_CHARS))
    return _single_or_list(items)


def _normalize_url(base_url: str, url: Optional[str]) -> Optional[str]:
    """Absolute URL without fragment, with lower-case scheme and host."""
    if not url:
        return None
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
        return urlunsplit(
            (parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, "")
        )
    except ValueError:
        return None


def _extract_links(page: PageIndex, base_url: str) -> Dict[str, List[Dict[str, Any]]]:
    """Extract links and images, each URL once."""
    head = page.first("head")

    out_a: List[Dict[str, Any]] = []
    seen_a: set[str] = set()
    for position in page.positions("a"):
        if len(out_a) >= MAX_LINKS:
            break
        tag = page.tags[position]
        href_raw = tag.get("href") or ""
        href_norm = _normalize_url(base_url, href_raw)
        if href_norm:
            if href_norm in seen_a:
                continue
            seen_a.add(href_norm)
        entry: Dict[str, Any] = {
            "href_raw": href_raw,  # RAW as primary
            "href_norm": href_norm,  # Normalized for internal use
            "anchor_text": page.text(position, " ", MAX_LINK_TEXT_CHARS),
            "source": "html_head" if page.is_inside(position, head) else "html_body",
        }
        rel = rel_tokens(tag.get("rel"))
        if rel:
            entry["rel"] = rel
        out_a.append(entry)

    out_img: List[Dict[str, Any]] = []
    seen_img: set[str] = set()
    for position in page.positions("img"):
        if len(out_img) >= MAX_LINKS:
            break
        tag = page.tags[position]
        src_raw = tag.get("src") or ""
        src_norm = _normalize_url(base_url, src_raw)
        if src_norm:
            if src_norm in seen_img:
                continue
            seen_img.add(src_norm)
        out_img.append(
            {
                "src_raw": src_raw,  # RAW as primary
                "src_norm": src_norm,  # Normalized for internal use
                "alt_text": clip(tag.get("alt") or "", MAX_LINK_TEXT_CHARS),
            }
        )

    return {"a": out_a, "img": out_img}


def _normalize_hreflang(hreflang_raw: str) -> str:
    """Normalize an hreflang code."""
    s = hreflang_raw.strip().replace("_", "-")  # Convert underscores to hyphens first
    if s.lower() == "x-default":
        return "x-default"
    parts = [p.strip() for p in s.split("-") if p != ""]
    norm_parts: List[str] = []
    for i, part in enumerate(parts):
        if not part:
            continue
        if i == 0:
            # First subtag is language (mechanically lowercased)
            norm_parts.append(part.lower())
        elif len(part) == 4 and part.isalpha():
            # Script: TitleCase
            norm_parts.append(part.title())
        elif (len(part) == 2 and part.isalpha()) or (len(part) == 3 and part.isdigit()):
            # Region: upper or numeric macro region (e.g., 419)
            norm_parts.append(part.upper())
        else:
            # Other subtags: lower
            norm_parts.append(part.lower())
    return "-".join(norm_parts)


def _extract_hreflang(page: PageIndex, base_url: str) -> Dict[str, Any]:
    """Extract <link rel="alternate"> entries and their URLs per language code."""
    body = page.first("body")
    links: List[Dict[str, Any]] = []
    # Dicts keep the order and drop repeated URLs without searching a list.
    urls_by_code: Dict[str, Dict[str, None]] = {}

    for position in page.positions("link"):
        if len(links) >= MAX_HREFLANG_LINKS:
            break
        tag = page.tags[position]
        if "alternate" not in rel_tokens(tag.get("rel")):
            continue
        hreflang_raw = clip(tag.get("hreflang") or "", MAX_META_NAME_CHARS)
        hreflang_norm = _normalize_hreflang(hreflang_raw)
        href_raw = tag.get("href") or ""
        href_norm = _normalize_url(base_url, href_raw)
        links.append(
            {
                "rel": "alternate",
                "hreflang_raw": hreflang_raw,  # RAW as primary
                "hreflang_norm": hreflang_norm,  # Normalized for internal use
                "href_raw": href_raw,  # RAW as primary
                "href_norm": href_norm,  # Normalized for internal use
                "source": "html_body" if page.is_inside(position, body) else "html_head",
            }
        )
        if hreflang_norm and href_norm:
            urls_by_code.setdefault(hreflang_norm, {})[href_norm] = None

    by_code = {code: list(urls) for code, urls in urls_by_code.items()}
    return {"links": links, "by_code": by_code}


def _main_content(page: PageIndex, body: int) -> Tuple[List[int], bytearray]:
    """Find the block tags and the strings of the body that are not noise.

    Returns the positions of the blocks and one flag per page string. Noise is
    skipped while walking, nothing is removed from the tree. The whole <header>
    is noise except for an <h1> in it, which usually is the title of the page.
    """
    blocks: List[int] = []
    is_content = bytearray(len(page.strings))

    def mark_strings(position: int, flag: bytes) -> None:
        start, end = page.string_start[position], page.string_end[position]
        is_content[start:end] = flag * (end - start)

    def walk(position: int, end: int, keep_header_h1: bool) -> None:
        while position < end:
            name = page.tags[position].name
            if name not in _NOISE_TAGS:
                if name in _BLOCK_TAGS:
                    blocks.append(position)
                position += 1
                continue
            mark_strings(position, b"\0")
            noise_end = page.tag_end[position]
            if name == "header" and keep_header_h1:
                walk_header(position + 1, noise_end)
            position = noise_end

    def walk_header(position: int, end: int) -> None:
        while position < end:
            if page.tags[position].name != "h1":
                position += 1
                continue
            mark_strings(position, b"\1")
            walk(position, page.tag_end[position], False)
            position = page.tag_end[position]

    mark_strings(body, b"\1")
    walk(body + 1, page.tag_end[body], True)
    return blocks, is_content


def _extract_body_text(page: PageIndex) -> Dict[str, Any]:
    """
    Extract clean body text.

    Skips noise elements (nav, footer, aside, script, style, noscript,
    header, iframe, svg, form) to isolate main semantic content.
    Preserves <h1> even if it lives inside <header>.

    Returns:
        {"body_text": str, "word_count": int, "body_blocks": list[str]}
    """
    body = page.first("body")
    if body is None:
        return {"body_text": "", "word_count": 0, "body_blocks": []}

    block_positions, is_content = _main_content(page, body)
    strings = [text for text, keep in zip(page.strings, is_content, strict=True) if keep]
    # content_before[i] is the number of content strings before page string i.
    content_before = list(accumulate(is_content, initial=0))

    blocks: List[str] = []
    seen_text: set[str] = set()
    seen_ranges: set[Tuple[int, int]] = set()
    room = MAX_BODY_TEXT_CHARS
    for position in block_positions:
        start = content_before[page.string_start[position]]
        end = content_before[page.string_end[position]]
        if (start, end) in seen_ranges:
            continue  # a wrapper around the same text
        seen_ranges.add((start, end))
        text = join_clipped(strings, start, end, "", room)
        text = re.sub(r"\s+", " ", text).strip()
        if not text or text in seen_text:
            continue
        seen_text.add(text)
        blocks.append(text)
        room -= len(text)
        if room <= 0:
            break

    # Flat body_text for backward compatibility
    body_text = " ".join(blocks)
    return {
        "body_text": body_text,
        # Words are separated by exactly one space here.
        "word_count": body_text.count(" ") + 1 if body_text else 0,
        "body_blocks": blocks,
    }
