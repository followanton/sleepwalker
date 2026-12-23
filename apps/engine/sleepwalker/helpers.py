import os
from typing import Optional
from urllib.parse import urlsplit

# User agent for page fetches: a current desktop Chrome string plus a product
# token, so sites see a normal browser profile and can still tell the fetcher
# apart.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36 "
    "Sleepwalker-SEO-Spider/1.0"
)


# Limit for each file of a run directory. The results of a page can be much
# larger than the page: nested items repeat what is inside them, and every
# nesting level adds indentation to every line.
MAX_RUN_FILE_BYTES = 5 * 1024 * 1024


def save_debug_html(
    url: str,
    html: str,
    mode: str,
    variant: Optional[str] = None,
    base_dir: Optional[str] = None,
) -> None:
    """Save fetched HTML into a run directory as <host>_<mode>[_<variant>].html.

    Does nothing without base_dir, so extraction never writes into the
    process working directory. Keeps the first MAX_RUN_FILE_BYTES of the page.
    """
    if not base_dir:
        return
    try:
        host = urlsplit(url).netloc.replace(":", "_")
        os.makedirs(base_dir, exist_ok=True)
        fname = f"{host}_{mode}_{variant}.html" if variant else f"{host}_{mode}.html"
        path = os.path.join(base_dir, os.path.basename(fname))
        with open(path, "wb") as f:
            f.write(html.encode("utf-8", "replace")[:MAX_RUN_FILE_BYTES])
    except Exception:
        # Silently fail to avoid breaking the main flow
        pass


def normalize_error_kind(error_message: Optional[str]) -> Optional[str]:
    """
    Normalize error messages into standardized error kinds for consistent reporting.

    Args:
        error_message: The raw error message string

    Returns:
        Standardized error kind or None if no error
    """
    if not error_message:
        return None

    error_lower = str(error_message).lower()

    # Network/HTTP errors
    if any(
        keyword in error_lower
        for keyword in ["http", "httperror", "status code", "404", "500", "502", "503"]
    ):
        return "http"

    # Timeout errors
    if any(keyword in error_lower for keyword in ["timeout", "timed out", "time out"]):
        return "timeout"

    # Connection errors
    if any(
        keyword in error_lower
        for keyword in ["connection", "connect", "network", "dns", "resolve"]
    ):
        return "network"

    # Browser or page loading errors
    if any(
        keyword in error_lower
        for keyword in ["playwright", "browser", "page", "navigation"]
    ):
        return "browser"

    # Parsing/content errors
    if any(
        keyword in error_lower
        for keyword in ["parse", "parsing", "xml", "json", "invalid"]
    ):
        return "parse"

    # Permission/access errors
    if any(
        keyword in error_lower
        for keyword in ["permission", "access", "forbidden", "unauthorized"]
    ):
        return "access"

    # Generic fallback
    return "unknown"
