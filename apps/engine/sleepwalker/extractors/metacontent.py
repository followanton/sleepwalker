from typing import Any, Dict, List, Optional
import re

try:
    from bs4 import BeautifulSoup  # type: ignore
except Exception:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


def _get_soup(html: Optional[str]) -> Optional["BeautifulSoup"]:
    if not html or not isinstance(html, str) or not html.strip():
        return None
    if BeautifulSoup is None:
        return None
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return None


def _meta_content(soup: "BeautifulSoup", name: str) -> Optional[str]:
    try:
        # Match meta name case-insensitively; allow attributes in any order
        tag = soup.find(
            "meta", attrs={"name": re.compile(rf"^{re.escape(name)}$", re.IGNORECASE)}
        )
        if tag and tag.has_attr("content"):
            val = str(tag.get("content") or "").strip()
            return val if val != "" else None
    except Exception:
        pass
    return None


def _heading_texts(soup: "BeautifulSoup", level: str) -> List[str]:
    out: List[str] = []
    try:
        for h in soup.find_all(level):
            txt = h.get_text(separator=" ", strip=True)
            if txt is None:
                continue
            txt = txt.strip()
            out.append(txt)
    except Exception:
        pass
    return out


def extract_metacontent(html: Optional[str]) -> Dict[str, Any]:
    """
    Extract meta title/description/keywords and heading tags (H1..H6), plus common legacy keys.
    Returns a dict with keys: title, description, keywords, h1..h6, and additional meta keys.
    Title/description/keywords are string or None; headings are arrays of strings.
    Additional meta keys are raw strings or None.
    """
    soup = _get_soup(html)
    if not soup:
        return {
            "title": None,
            "description": None,
            "keywords": None,
            # extended keys
            "revisit-after": None,
            "author": None,
            "copyright": None,
            "language": None,
            "subject": None,
            "rating": None,
            "coverage": None,
            "distribution": None,
            "pagekey": None,
            "generator": None,
            "facebook-domain-verification": None,
            "p:domain_verify": None,
            # headings
            "h1": [],
            "h2": [],
            "h3": [],
            "h4": [],
            "h5": [],
            "h6": [],
        }

    title_val: Optional[str] = None
    try:
        t = soup.find("title")
        if t:
            title_val = t.get_text(strip=True)
            if isinstance(title_val, str):
                title_val = title_val.strip()
    except Exception:
        title_val = None

    desc_val = _meta_content(soup, "description")
    kw_val = _meta_content(soup, "keywords")

    # Extended legacy/common keys (case-insensitive lookups)
    ext_keys = [
        "revisit-after",
        "author",
        "copyright",
        "language",
        "subject",
        "rating",
        "coverage",
        "distribution",
        "generator",
        # verification extras
        "facebook-domain-verification",
        "p:domain_verify",
    ]
    ext: Dict[str, Optional[str]] = {k: None for k in (list(ext_keys) + ["pagekey"])}
    # pageKey -> pagekey normalized key
    pagekey_val = _meta_content(soup, "pageKey") or _meta_content(soup, "pagekey")
    ext["pagekey"] = pagekey_val
    for k in ext_keys:
        ext[k] = _meta_content(soup, k)

    return {
        "title": title_val,
        "description": desc_val,
        "keywords": kw_val,
        # extended keys
        **ext,
        # headings
        "h1": _heading_texts(soup, "h1"),
        "h2": _heading_texts(soup, "h2"),
        "h3": _heading_texts(soup, "h3"),
        "h4": _heading_texts(soup, "h4"),
        "h5": _heading_texts(soup, "h5"),
        "h6": _heading_texts(soup, "h6"),
    }
