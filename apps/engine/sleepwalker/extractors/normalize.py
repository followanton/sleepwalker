from typing import Optional
from urllib.parse import urljoin, urlsplit, urlunsplit


def normalize_canonical(candidate_url: str, page_url: str) -> str:
    try:
        absolute = urljoin(page_url, candidate_url)
    except Exception:
        absolute = candidate_url
    parts = urlsplit(absolute)
    scheme = (parts.scheme or "").lower()
    netloc = (parts.netloc or "").lower()
    # Drop fragment, keep query as-is
    return urlunsplit((scheme, netloc, parts.path, parts.query, ""))


def collapse_directive_whitespace(value: str) -> str:
    """Write comma-separated directives as "a, b" with single inner spaces.

    Same result as re.sub(r"\\s*,\\s*", ", ", v) followed by collapsing
    whitespace runs and stripping, but linear in the input length. The regex
    form backtracks quadratically on long whitespace runs, and robots values
    come from fetched pages and response headers.
    """
    return ", ".join(" ".join(part.split()) for part in value.split(",")).strip()


def _clean_robots_value(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    v = str(val).strip().lower()
    if not v:
        return None
    # Accept only if contains meaningful token
    if not any(tok in v for tok in ("index", "noindex", "follow", "nofollow")):
        return None
    return collapse_directive_whitespace(v)
