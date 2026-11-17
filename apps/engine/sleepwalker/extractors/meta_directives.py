from typing import Any, Dict, Optional

try:
    from bs4 import BeautifulSoup  # type: ignore
except Exception:  # pragma: no cover
    BeautifulSoup = None  # type: ignore


# Core http-equiv directives (always present in output, null if not found)
_CORE_HTTP_EQUIV_KEYS = {
    "cache-control",
    "expires",
    "pragma",
    "refresh",
    "unavailable_after",
}

# Core name-based directives (always present in output, null if not found)
_CORE_NAME_KEYS = {
    "robots",
    "googlebot",
    "distribution",
    "copyright",
    "revisit-after",
    "unavailable_after",
    "google-site-verification",
    "msvalidate.01",
    "yandex-verification",
    "baidu-site-verification",
}


def _get_soup(html: Optional[str]):
    if not html or not isinstance(html, str) or not html.strip():
        return None
    if BeautifulSoup is None:
        return None
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return None


def extract_meta_directives(html: Optional[str]) -> Dict[str, Any]:
    """
    Consolidated meta directives extraction with core fields + fallback.

    Core functionality: Always includes core fields (null if not found)
    Fallback extraction: Captures any other meta name/http-equiv tags found

    Returns unified structure:
    {
        "name_directives": {core_fields + any_other_name_tags},
        "http_equiv": {core_fields + any_other_http_equiv_tags}
    }
    """
    soup = _get_soup(html)

    # Initialize core fields with null (always present)
    name_directives: Dict[str, Optional[str]] = {k: None for k in _CORE_NAME_KEYS}
    http_equiv: Dict[str, Optional[str]] = {k: None for k in _CORE_HTTP_EQUIV_KEYS}

    if not soup:
        return {
            "name_directives": name_directives,
            "http_equiv": http_equiv,
        }

    for meta in soup.find_all("meta"):
        try:
            # http-equiv directives (core + fallback)
            hev = meta.get("http-equiv") or meta.get("http_equiv")
            if hev and meta.has_attr("content"):
                k = str(hev).strip().lower()
                v = str(meta.get("content") or "").strip()
                if v and k not in http_equiv:  # First occurrence wins
                    http_equiv[k] = v
                elif v and k in _CORE_HTTP_EQUIV_KEYS:  # Update core field
                    http_equiv[k] = v

            # name directives (core + fallback)
            nm = meta.get("name")
            if nm and meta.has_attr("content"):
                nk = str(nm).strip().lower()
                v = str(meta.get("content") or "").strip()
                if v and nk not in name_directives:  # First occurrence wins
                    name_directives[nk] = v
                elif v and nk in _CORE_NAME_KEYS:  # Update core field
                    name_directives[nk] = v
        except Exception:
            continue

    return {
        "name_directives": name_directives,
        "http_equiv": http_equiv,
    }
