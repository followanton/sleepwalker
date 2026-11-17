import re
from typing import Optional, Dict, Any

from ..helpers import normalize_error_kind
from .normalize import collapse_directive_whitespace

# Bounded: the URL part stops at "<" or ">" and has a length cap, so a
# crafted Link header cannot make the scan quadratic.
_LINK_CANONICAL_RE = re.compile(
    r'<([^<>]{1,2048})>;\s*rel\s*=\s*["\']?canonical["\']?', re.IGNORECASE
)


def extract_seo_headers(
    headers_dict: Optional[Dict[str, str]], error: Optional[str] = None
) -> Dict[str, Any]:
    """
    Extract SEO-relevant HTTP headers in the same shape as the page extraction result.

    Args:
        headers_dict: Dictionary of HTTP response headers (case-insensitive keys)
        error: Optional error message if header extraction failed

    Returns:
        Dictionary with SEO-relevant header data in the page extraction format
    """
    if not headers_dict:
        headers_dict = {}

    # Normalize header keys to lowercase for consistent access
    headers_lower = {k.lower(): v for k, v in headers_dict.items()}

    # Extract canonical from Link header
    canonical_header = None
    canonical_source = None
    link_header = headers_lower.get("link")
    if link_header:
        canonical_header = _parse_link_header_for_canonical(link_header)
        if canonical_header:
            canonical_source = "http_header"

    # Extract robots directives from X-Robots-Tag
    robots_header = None
    robots_source = None
    robots_raw = headers_lower.get("x-robots-tag")
    if robots_raw:
        robots_header = _clean_robots_value(robots_raw)
        if robots_header:
            robots_source = "http_header"

    # Extract Googlebot-specific directives
    googlebot_header = None
    googlebot_raw = headers_lower.get("x-googlebot")
    if googlebot_raw:
        googlebot_header = _clean_robots_value(googlebot_raw)

    # Content-Type analysis
    content_type = headers_lower.get("content-type", "")
    charset = None
    if content_type:
        charset_match = re.search(r"charset=([^;\s]+)", content_type, re.IGNORECASE)
        if charset_match:
            charset = charset_match.group(1)

    # Security and SEO-relevant headers
    security_headers = {}

    # Security headers that affect SEO
    security_header_names = [
        "strict-transport-security",
        "content-security-policy",
        "x-frame-options",
        "x-content-type-options",
        "referrer-policy",
    ]

    for header_name in security_header_names:
        value = headers_lower.get(header_name)
        if value:
            security_headers[header_name.replace("-", "_")] = value

    # Cache and performance headers
    cache_headers = {}
    cache_header_names = ["cache-control", "expires", "etag", "last-modified", "vary"]

    for header_name in cache_header_names:
        value = headers_lower.get(header_name)
        if value:
            cache_headers[header_name.replace("-", "_")] = value

    # Server and technology headers
    server_headers = {}
    server_header_names = ["server", "x-powered-by", "x-generator"]

    for header_name in server_header_names:
        value = headers_lower.get(header_name)
        if value:
            server_headers[header_name.replace("-", "_")] = value

    # Redirect headers
    redirect_headers = {}
    redirect_header_names = ["location", "refresh"]

    for header_name in redirect_header_names:
        value = headers_lower.get(header_name)
        if value:
            redirect_headers[header_name] = value

    # Build result structure matching the page extraction format
    result = {
        # Core SEO fields (matching the page extraction structure)
        "canonical": canonical_header,
        "canonical_source": canonical_source,
        "robots": robots_header,
        "robots_source": robots_source,
        # HTTP-specific SEO data
        "content_type": content_type or None,
        "charset": charset,
        "googlebot_directives": googlebot_header,
        # Categorized headers
        "security_headers": security_headers if security_headers else {},
        "cache_headers": cache_headers if cache_headers else {},
        "server_headers": server_headers if server_headers else {},
        "redirect_headers": redirect_headers if redirect_headers else {},
        # Error handling (matching the page extraction structure)
        "error": error,
        "error_kind": normalize_error_kind(error),
        # Summary flags (matching the page extraction structure)
        "summary": {
            "has_canonical": bool(canonical_header),
            "has_robots": bool(robots_header),
            "has_googlebot_directives": bool(googlebot_header),
            "has_security_headers": bool(security_headers),
            "has_cache_headers": bool(cache_headers),
            "is_html": bool(content_type and "text/html" in content_type.lower()),
            "has_charset": bool(charset),
        },
    }

    return result


def _parse_link_header_for_canonical(link_header: str) -> Optional[str]:
    """Parse Link header for canonical URL."""
    if not link_header:
        return None

    # Format: <url>; rel="canonical"
    match = _LINK_CANONICAL_RE.search(link_header)
    if match:
        return match.group(1).strip()

    return None


def _clean_robots_value(val: Optional[str]) -> Optional[str]:
    """Clean and normalize robots directive value."""
    if not val:
        return None

    v = str(val).strip().lower()
    if not v:
        return None

    # Accept only if contains meaningful robot directive tokens
    meaningful_tokens = [
        "index",
        "noindex",
        "follow",
        "nofollow",
        "archive",
        "noarchive",
        "snippet",
        "nosnippet",
        "translate",
        "notranslate",
        "imageindex",
        "noimageindex",
        "all",
        "none",
        "max-snippet",
        "max-image-preview",
        "max-video-preview",
    ]

    if not any(token in v for token in meaningful_tokens):
        return None

    # Normalize whitespace around commas
    return collapse_directive_whitespace(v)
