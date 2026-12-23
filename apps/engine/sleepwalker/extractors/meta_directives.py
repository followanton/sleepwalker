from typing import Any, Collection, Dict, Optional

from .limits import MAX_META_ENTRIES, MAX_META_NAME_CHARS, MAX_META_VALUE_CHARS, clip
from .page_index import PageIndex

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


def _keep_directive(
    directives: Dict[str, Optional[str]],
    core_keys: Collection[str],
    name: str,
    content: str,
) -> None:
    """Store one directive. The last core value wins, otherwise the first one."""
    key = name.strip().lower()[:MAX_META_NAME_CHARS]
    value = clip(content.strip(), MAX_META_VALUE_CHARS)
    if not value:
        return
    if key in core_keys:
        directives[key] = value
    elif key not in directives and len(directives) < MAX_META_ENTRIES:
        directives[key] = value


def extract_meta_directives(page: PageIndex) -> Dict[str, Any]:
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
    name_directives: Dict[str, Optional[str]] = {k: None for k in _CORE_NAME_KEYS}
    http_equiv: Dict[str, Optional[str]] = {k: None for k in _CORE_HTTP_EQUIV_KEYS}

    for position in page.positions("meta"):
        meta = page.tags[position]
        content = meta.get("content")
        if content is None:
            continue
        equiv_name = meta.get("http-equiv") or meta.get("http_equiv")
        if equiv_name:
            _keep_directive(http_equiv, _CORE_HTTP_EQUIV_KEYS, equiv_name, content)
        name = meta.get("name")
        if name:
            _keep_directive(name_directives, _CORE_NAME_KEYS, name, content)

    return {
        "name_directives": name_directives,
        "http_equiv": http_equiv,
    }
