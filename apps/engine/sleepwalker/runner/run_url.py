"""Static extraction for one URL: fetch the page once, then extract signals.

Pages are fetched with a plain HTTP(S) request (no browser). The response
headers recorded by that fetch are reused for the header analysis, so a page
is never requested twice.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List

from ..extractors.headers import extract_seo_headers
from ..extractors.meta_utils import extract_standard_meta
from ..extractors.normalize import _clean_robots_value, normalize_canonical
from ..extractors.shared_parser import extract_all_with_shared_parser
from ..fetchers import detect_static_challenge, fetch_ssr_html
from ..helpers import normalize_error_kind, save_debug_html
from ..parsers import (
    extract_canonical,
    extract_meta_by_name,
    extract_meta_robots,
)
from ..state_manager import state_manager
from ..version import get_engine_version

# Fallback shape when shared_parser fails. Must stay in sync with
# extract_all_with_shared_parser's return shape.
_EMPTY_SHARED_PARSER_RESULT: Dict[str, Any] = {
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

_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_MAX_REDIRECT_STEPS = 5


def _no_challenge() -> Dict[str, Any]:
    return {
        "challenge_detected": False,
        "challenge_resolved": False,
        "challenge_vendor": None,
    }


def run_url(
    base_url: str,
    rules: Dict[str, Any],
    debug_html_flag: bool,
    *,
    ssr_profile: str = "viewsource",
    referer: str | None = None,
    run_dir: str | None = None,
) -> Dict[str, Any]:
    """Fetch base_url statically and return the extraction result."""

    url = base_url
    result: Dict[str, Any] = {
        "base_url": base_url,
        "requested_url": None,
        "redirects": {},
        "variants": {},
    }

    try:
        ssr_html, ssr_err, h_canonical, h_robots = fetch_ssr_html(
            url, profile=ssr_profile, referer=referer
        )
    except Exception as exc:
        ssr_html, ssr_err, h_canonical, h_robots = None, str(exc), None, None

    # A static fetch cannot solve a bot challenge; detect one so downstream
    # never treats the interstitial as page content.
    ssr_flags = _no_challenge()
    try:
        trace = state_manager.get_ssr_raw_trace()
        detected, vendor = detect_static_challenge(
            ssr_html,
            getattr(trace, "status", None),
            getattr(trace, "headers", None) or {},
        )
        if detected:
            ssr_flags = {
                "challenge_detected": True,
                "challenge_resolved": False,
                "challenge_vendor": vendor,
            }
    except Exception:
        pass

    do_extract = bool(ssr_html)
    if debug_html_flag and ssr_html and run_dir:
        save_debug_html(url, ssr_html, "ssr", base_dir=run_dir)

    canon_html = extract_canonical(ssr_html) if do_extract else None
    robots_html = extract_meta_robots(ssr_html) if do_extract else None
    # Raw robots value, exactly as written in the HTML
    robots_html_raw = extract_meta_by_name(ssr_html, "robots") if do_extract else None

    canon_raw = canon_html if canon_html else h_canonical
    canon_source = "html_head" if canon_html else ("http_header" if canon_raw else None)
    canon_norm = normalize_canonical(canon_raw, url) if canon_raw else None
    robots = (
        _clean_robots_value(robots_html)
        if robots_html
        else _clean_robots_value(h_robots)
    )
    robots_source = "html_head" if robots_html else ("http_header" if robots else None)

    meta_map: Dict[str, Any] = {}
    if do_extract:
        try:
            meta_map.update(extract_standard_meta(ssr_html))
        except Exception:
            pass

    # One parse feeds all HTML extractors.
    shared_data: Dict[str, Any] = {}
    if do_extract:
        try:
            shared_data = extract_all_with_shared_parser(ssr_html, base_url=url)
        except Exception:
            shared_data = _EMPTY_SHARED_PARSER_RESULT.copy()

    og_map: Dict[str, Any] = shared_data.get("open_graph", {})
    sd_map = shared_data.get("structured_data") if do_extract else None

    # Status and final URL from the fetch trace
    status = None
    final_url = None
    chain: List[Dict[str, Any]] = []
    try:
        trace_data = state_manager.get_ssr_raw_trace()
        if trace_data:
            status = trace_data.status
            final_url = trace_data.final_url
            chain = trace_data.redirect_chain or []
    except Exception:
        pass

    redirect_steps = [
        step
        for step in chain
        if isinstance(step.get("status"), int) and step["status"] in _REDIRECT_STATUSES
    ]
    limit_reached = len(redirect_steps) > _MAX_REDIRECT_STEPS
    if limit_reached:
        ssr_html = None
        if ssr_err is None:
            ssr_err = f"redirect limit reached (>{_MAX_REDIRECT_STEPS})"

    ssr: Dict[str, Any] = {
        "canonical": canon_raw,  # Raw value, exactly as in the HTML
        "canonical_normalized": canon_norm,  # Normalized, for internal use
        "canonical_source": canon_source,
        "robots": robots_html_raw or h_robots,  # Raw value, exactly as in the HTML
        "robots_normalized": robots,  # Normalized, for internal use
        "robots_source": robots_source,
        "meta": meta_map,
        "error": ssr_err,
        "error_kind": normalize_error_kind(ssr_err),
        "challenge_detected": bool(ssr_flags.get("challenge_detected")),
        "challenge_resolved": bool(ssr_flags.get("challenge_resolved")),
        "challenge_vendor": ssr_flags.get("challenge_vendor"),
        "http_status": status,
        "final_url": final_url or url,
        "summary": {
            "has_canonical": bool(canon_norm),
            "canonical_source": canon_source,
            "has_robots": bool(robots),
        },
    }
    redirect_record: Dict[str, Any] = {
        "final_url": final_url or url,
        "http_status": status,
        "redirect_chain": chain,
    }
    if limit_reached:
        redirect_record["limit_reached"] = True
        redirect_record["limit"] = _MAX_REDIRECT_STEPS
        redirect_record["message"] = (
            f"Stopped after redirect loop (over {_MAX_REDIRECT_STEPS} redirects)"
        )
    result["redirects"]["ssr"] = redirect_record

    if sd_map is not None:
        ssr["structured_data"] = sd_map
    ssr["open_graph"] = og_map
    if do_extract:
        ssr["twitter_cards"] = shared_data.get("twitter_cards", {})
        ssr["metacontent"] = shared_data.get("metacontent", {})
        ssr["meta_directives"] = shared_data.get("meta_directives", {})
        ssr["links"] = shared_data.get("links", {"a": [], "img": []})
        ssr["hreflang"] = shared_data.get("hreflang", {"links": [], "by_code": {}})
        ssr["scripts"] = shared_data.get("scripts", {"head_scripts": [], "summary": {}})
        ssr["body_text"] = shared_data.get("body_text", {"body_text": "", "word_count": 0})
    result["ssr"] = ssr

    # HTTP header analysis reuses the headers recorded by the page fetch.
    headers_data: Dict[str, str] = {}
    headers_error = None
    if ssr_html:
        try:
            headers_data = state_manager.get_headers_dict("ssr_raw") or {}
        except Exception:
            headers_data = {}
    if not headers_data and ssr_err:
        headers_error = ssr_err
    result["headers"] = extract_seo_headers(headers_data, headers_error)

    # Rule evaluation is not part of this extractor; the fields stay for the
    # result format.
    result["observations"] = []
    result["expectation_results"] = []
    now = datetime.now(timezone.utc)
    result["summary"] = {
        "schema_version": "1.0",
        "engine_version": get_engine_version(),
        "errors": 0,
        "warns": 0,
        "notes": 0,
        "error_present": False,
        "challenge_detected": bool(ssr.get("challenge_detected")),
        "challenge_vendor": ssr.get("challenge_vendor"),
        "has_ssr": True,
        "has_csr": False,
        "generated_at": int(now.timestamp()),
        "generated_at_iso": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
    }

    result["requested_url"] = base_url
    return result
