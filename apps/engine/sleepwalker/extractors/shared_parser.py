from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
import re
from urllib.parse import urljoin
from .scripts import _extract_scripts_with_soup


class SharedHTMLParser:
    """
    Shared HTML parser that creates a single BeautifulSoup instance and
    provides it to all extractors, so the page is parsed once.

    Raw page HTML is parsed with lxml only. Python's html.parser takes
    quadratic time on some malformed input (for example "<meta<meta<meta..."),
    so it is never used as a fallback for untrusted markup.
    """

    def __init__(self, html: Optional[str]):
        self.html = html
        self._soup = None
        self._parsed = False

    def get_soup(self) -> Optional[BeautifulSoup]:
        """Return the lxml BeautifulSoup instance, parsing on first access."""
        if not self._parsed:
            self._parse_html()
        return self._soup

    def _parse_html(self):
        self._parsed = True
        if not self.html:
            return
        try:
            self._soup = BeautifulSoup(self.html, "lxml")
        except Exception:
            self._soup = None

    def has_soup(self) -> bool:
        """Check if the document parsed."""
        if not self._parsed:
            self._parse_html()
        return self._soup is not None


def create_shared_parser(html: Optional[str]) -> SharedHTMLParser:
    """
    Factory function to create a shared HTML parser.
    This will be used by all extractors to eliminate redundant parsing.
    """
    return SharedHTMLParser(html)


def extract_all_with_shared_parser(
    html: Optional[str], base_url: Optional[str] = None
) -> Dict[str, Any]:
    """
    Extract all HTML-based data using a single shared parser.
    The HTML is parsed once and the tree is shared by every extractor.

    Returns a dict with all extracted data:
    - open_graph: Open Graph meta tags
    - twitter_cards: Twitter Card meta tags
    - structured_data: JSON-LD, microdata, RDFa, etc.
    - metacontent: Standard meta tags
    - meta_directives: Meta directives (robots, googlebot, etc.)
    - links: All links with analysis
    - hreflang: Hreflang links and analysis
    """
    result = {
        "open_graph": {},
        "twitter_cards": {},
        "structured_data": {
            "json_ld": [],
            "microdata": [],
            "rdfa": [],
            "microformats": [],
            "open_graph": [],
            "dublin_core": [],
        },
        "metacontent": {},
        "meta_directives": {},
        "links": {"a": [], "img": []},
        "hreflang": {"links": [], "by_code": {}},
        "scripts": {"head_scripts": [], "summary": {}},
        "body_text": {"body_text": "", "word_count": 0},
    }

    if not html:
        return result

    # Create shared parser (parses HTML only once)
    parser = SharedHTMLParser(html)
    working_soup = parser.get_soup()

    if working_soup:
        # Extract Open Graph using shared soup
        result["open_graph"] = _extract_og_with_soup(working_soup)

        # Extract Twitter Cards using shared soup
        result["twitter_cards"] = _extract_twitter_with_soup(working_soup)

        # Extract metacontent using the full extractor (includes title tag)
        from .metacontent import extract_metacontent

        result["metacontent"] = extract_metacontent(html)

        # Extract meta directives using dedicated extractor (consolidated approach)
        from .meta_directives import extract_meta_directives

        result["meta_directives"] = extract_meta_directives(html)

        # Extract links using shared soup
        result["links"] = _extract_links_with_soup(working_soup, base_url or "")

        # Extract hreflang using shared soup
        result["hreflang"] = _extract_hreflang_with_soup(working_soup, base_url or "")

        # Extract scripts using shared soup
        result["scripts"] = _extract_scripts_with_soup(working_soup, base_url or "")

        # Extract body text: feeds the Content Analysis pipeline (ca_* modules).
        # Uses independent re-parse so it cannot affect the shared soup
        # used by the extractors above.  ~40 ms overhead on a 189 KB page.
        result["body_text"] = _extract_body_text_with_soup(working_soup)

    # Extract structured data (uses extruct, not BeautifulSoup)
    try:
        import extruct  # type: ignore

        res = extruct.extract(
            html,
            base_url=base_url,
            syntaxes=["json-ld", "microdata", "rdfa", "microformat"],
            uniform=True,
            errors="ignore",
        )
        result["structured_data"]["json_ld"] = res.get("json-ld") or []
        result["structured_data"]["microdata"] = res.get("microdata") or []
        result["structured_data"]["rdfa"] = res.get("rdfa") or []
        result["structured_data"]["microformats"] = res.get("microformat") or []
        result["structured_data"]["open_graph"] = res.get("opengraph") or []
        result["structured_data"]["dublin_core"] = res.get("dublincore") or []
    except Exception:
        pass

    return result


def _extract_og_with_soup(soup: BeautifulSoup) -> Dict[str, Any]:
    """Extract Open Graph data using an existing BeautifulSoup instance."""
    og: Dict[str, Any] = {}

    try:
        tags = soup.select('meta[property^="og:" i]')  # type: ignore
    except Exception:
        tags = []

    items: Dict[str, List[str]] = {}
    for t in tags:
        try:
            key = t.get("property")
            if not isinstance(key, str) or not key.lower().startswith("og:"):
                continue
            val = t.get("content")
            if val is None:
                items.setdefault(key, []).append("")
                continue
            sval = str(val).strip()
            items.setdefault(key, []).append(sval)
        except Exception:
            continue

    # Convert single-item lists to strings
    for k, vals in items.items():
        og[k] = vals[0] if len(vals) == 1 else vals

    return og


def _extract_twitter_with_soup(soup: BeautifulSoup) -> Dict[str, Any]:
    """Extract Twitter Cards data using an existing BeautifulSoup instance."""
    tc: Dict[str, Any] = {}

    tags = soup.find_all("meta")
    acc: Dict[str, List[str]] = {}

    for m in tags:
        try:
            key = None
            prop = m.get("property")
            name = m.get("name")
            if isinstance(prop, str) and prop.lower().startswith("twitter:"):
                key = prop
            elif isinstance(name, str) and name.lower().startswith("twitter:"):
                key = name
            if not key:
                continue
            content = m.get("content")
            if content is None:
                continue
            val = str(content).strip()
            if not val:
                continue
            acc.setdefault(key, []).append(val)
        except Exception:
            continue

    # Convert single-item lists to strings
    for k, vals in acc.items():
        tc[k] = vals[0] if len(vals) == 1 else vals

    return tc


def _extract_metacontent_with_soup(soup: BeautifulSoup) -> Dict[str, Any]:
    """Extract standard meta content using an existing BeautifulSoup instance."""
    meta_map: Dict[str, Any] = {}

    # Extract common meta tags
    meta_tags = soup.find_all("meta")
    for tag in meta_tags:
        try:
            name = tag.get("name")
            content = tag.get("content")
            if name and content:
                name_lower = name.lower()
                if name_lower in [
                    "description",
                    "keywords",
                    "author",
                    "generator",
                    "application-name",
                ]:
                    meta_map[name_lower] = str(content).strip()
        except Exception:
            continue

    return meta_map


def _extract_meta_directives_with_soup(soup: BeautifulSoup) -> Dict[str, Any]:
    """Extract meta directives using an existing BeautifulSoup instance."""
    directives: Dict[str, Any] = {}

    # Extract robots and googlebot directives
    meta_tags = soup.find_all("meta")
    for tag in meta_tags:
        try:
            name = tag.get("name")
            content = tag.get("content")
            if name and content:
                name_lower = name.lower()
                if name_lower in ["robots", "googlebot"]:
                    # Parse directives (simplified version)
                    content_str = str(content).strip().lower()
                    tokens = [
                        t.strip()
                        for t in content_str.replace(",", " ").split()
                        if t.strip()
                    ]
                    directives[name_lower] = tokens
        except Exception:
            continue

    return directives


def _extract_links_with_soup(
    soup: BeautifulSoup, base_url: str
) -> Dict[str, List[Dict[str, Any]]]:
    """Extract links using an existing BeautifulSoup instance."""
    from urllib.parse import urlsplit, urlunsplit

    def _norm_url(base: str, href: Optional[str]) -> Optional[str]:
        if not href:
            return None
        try:
            abs_url = urljoin(base, href.strip())
            p = urlsplit(abs_url)
            return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, p.query, ""))
        except Exception:
            return None

    out_a: List[Dict[str, Any]] = []
    out_img: List[Dict[str, Any]] = []

    # Extract anchor links (compatible with extract_links format)
    seen_a: set[str] = set()
    for tag in soup.find_all("a"):
        try:
            href_raw = tag.get("href") or ""
            href_norm = _norm_url(base_url, href_raw)
            if href_norm and href_norm in seen_a:
                continue
            rel = tag.get("rel")
            rel_tokens: Optional[List[str]] = None
            try:
                if isinstance(rel, list):
                    rel_tokens = [str(x).strip().lower() for x in rel if str(x).strip()]
                elif isinstance(rel, str):
                    # split on spaces and commas
                    rel_tokens = [t for t in re.split(r"[,\s]+", rel.lower()) if t]
            except Exception:
                rel_tokens = None
            src = "html_body"
            try:
                if tag.find_parent("head") is not None:
                    src = "html_head"
            except Exception:
                pass
            anchor_text = tag.get_text(separator=" ", strip=True)
            entry = {
                "href_raw": href_raw,  # RAW as primary
                "href_norm": href_norm,  # Normalized for internal use
                "anchor_text": anchor_text,
                "source": src,
            }
            if rel_tokens:
                entry["rel"] = rel_tokens
            out_a.append(entry)
            if href_norm:
                seen_a.add(href_norm)
        except Exception:
            continue

    # Extract image links (compatible with extract_links format)
    seen_img: set[str] = set()
    for img in soup.find_all("img"):
        try:
            src_raw = img.get("src") or ""
            src_norm = _norm_url(base_url, src_raw)
            if src_norm and src_norm in seen_img:
                continue
            alt_text = img.get("alt") or ""
            out_img.append(
                {
                    "src_raw": src_raw,  # RAW as primary
                    "src_norm": src_norm,  # Normalized for internal use
                    "alt_text": alt_text,
                }
            )
            if src_norm:
                seen_img.add(src_norm)
        except Exception:
            continue

    return {"a": out_a, "img": out_img}


def _extract_hreflang_with_soup(soup: BeautifulSoup, base_url: str) -> Dict[str, Any]:
    """Extract hreflang data using an existing BeautifulSoup instance."""
    from urllib.parse import urlsplit, urlunsplit

    def _normalize_hreflang(hreflang_raw: Optional[str]) -> str:
        """Normalize an hreflang code."""
        if not hreflang_raw:
            return ""
        s = hreflang_raw.strip()
        if not s:
            return ""
        s = s.replace("_", "-")  # Convert underscores to hyphens first
        if s.lower() == "x-default":
            return "x-default"
        parts = [p for p in s.split("-") if p != ""]
        norm_parts: List[str] = []
        for i, p in enumerate(parts):
            pl = p.strip()
            if not pl:
                continue
            if i == 0:
                # First subtag is language (mechanically lowercased)
                norm_parts.append(pl.lower())
            elif len(pl) == 4 and pl.isalpha():
                # Script: TitleCase
                norm_parts.append(pl.title())
            elif (len(pl) == 2 and pl.isalpha()) or (len(pl) == 3 and pl.isdigit()):
                # Region: upper or numeric macro region (e.g., 419)
                norm_parts.append(pl.upper())
            else:
                # Other subtags: lower
                norm_parts.append(pl.lower())
        return "-".join(norm_parts) if norm_parts else ""

    def _normalize_href(base_url: str, href_raw: Optional[str]) -> Optional[str]:
        """Normalize href URL (simplified version)."""
        if not href_raw:
            return None
        try:
            abs_url = urljoin(base_url, href_raw.strip())
            p = urlsplit(abs_url)
            return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, p.query, ""))
        except Exception:
            return None

    links: List[Dict[str, Any]] = []
    by_code: Dict[str, List[str]] = {}

    # Extract hreflang links (compatible with extract_hreflang format)
    idx = 0
    for tag in soup.find_all("link"):
        try:
            rel = tag.get("rel")
            # rel can be a list or string
            rel_tokens = (
                [r.lower() for r in (rel if isinstance(rel, list) else [rel])]
                if rel
                else []
            )
            if "alternate" not in rel_tokens:
                continue
            hreflang_raw = tag.get("hreflang")
            href_raw = tag.get("href")
            src = "html_head"
            try:
                # detect source by ancestry
                if tag.find_parent("head") is not None:
                    src = "html_head"
                elif tag.find_parent("body") is not None:
                    src = "html_body"
                else:
                    src = "html_head"
            except Exception:
                src = "html_head"
            hreflang_norm = _normalize_hreflang(hreflang_raw)
            href_norm = _normalize_href(base_url, href_raw)
            links.append(
                {
                    "rel": "alternate",
                    "hreflang_raw": (
                        hreflang_raw if hreflang_raw is not None else ""
                    ),  # RAW as primary
                    "hreflang_norm": (
                        hreflang_norm if hreflang_norm is not None else ""
                    ),  # Normalized for internal use
                    "href_raw": (
                        href_raw if href_raw is not None else ""
                    ),  # RAW as primary
                    "href_norm": href_norm,  # Normalized for internal use
                    "source": src,
                    # Remove index - can be counted anyway
                }
            )
            idx += 1
            # by_code: skip empty codes; ordered de-dupe of href_norm (keep the list format)
            if hreflang_norm and href_norm:
                arr = by_code.setdefault(hreflang_norm, [])
                if href_norm not in arr:
                    arr.append(href_norm)
        except Exception:
            continue

    return {"links": links, "by_code": by_code}

def _extract_body_text_with_soup(soup: BeautifulSoup) -> Dict[str, Any]:
    """
    Extract clean body text from an existing BeautifulSoup instance.

    Re-parses from string to get a fully independent tree, so the shared soup
    used by other extractors (links, scripts, etc.) is never touched.

    Strips noise elements (nav, footer, aside, script, style, noscript,
    header, iframe, svg, form) to isolate main semantic content.
    Preserves <h1> even if it lives inside <header>.

    Returns:
        {"body_text": str, "word_count": int, "body_blocks": list[str]}
    """
    import re as _re

    _empty = {"body_text": "", "word_count": 0, "body_blocks": []}

    try:
        # Re-parse from string to get a completely independent tree
        # (copy.copy / deepcopy on BeautifulSoup shares tree nodes, so
        # mutations by other extractors would leak through). The input is
        # lxml's own serialized output, which is well formed, so html.parser
        # stays linear here.
        clone = BeautifulSoup(str(soup), "html.parser")
        body = clone.find("body")
        if not body:
            return _empty

        # Before stripping <header>, rescue any <h1> tags from inside it
        for header_tag in body.find_all("header"):
            for h1 in header_tag.find_all("h1"):
                header_tag.insert_before(h1.extract())

        # Strip noise elements
        noise_tags = [
            "script", "style", "noscript", "nav", "footer", "aside",
            "header", "iframe", "svg", "form",
        ]
        for tag_name in noise_tags:
            for tag in body.find_all(tag_name):
                tag.decompose()

        # Extract block-level text segments for structured output.
        # Walks semantic block elements to preserve paragraph boundaries.
        _block_tags = frozenset([
            "p", "h1", "h2", "h3", "h4", "h5", "h6",
            "li", "blockquote", "figcaption", "td",
        ])
        blocks = []
        seen_text = set()
        for el in body.find_all(_block_tags):
            txt = _re.sub(r"\s+", " ", el.get_text(strip=True)).strip()
            if txt and txt not in seen_text:
                seen_text.add(txt)
                blocks.append(txt)

        # Flat body_text for backward compatibility
        clean_text = " ".join(blocks)
        word_count = len(clean_text.split()) if clean_text else 0

        return {
            "body_text": clean_text,
            "word_count": word_count,
            "body_blocks": blocks,
        }

    except Exception:
        return {"body_text": "", "word_count": 0, "body_blocks": []}

