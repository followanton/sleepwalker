from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urljoin


def _extract_scripts_with_soup(soup, base_url: str = "") -> Dict[str, Any]:
    """Extract script tags from HTML head using an existing BeautifulSoup instance."""
    scripts_data = {
        "head_scripts": [],
        "summary": {
            "total_scripts": 0,
            "external_scripts": 0,
            "inline_scripts": 0,
            "async_scripts": 0,
            "defer_scripts": 0,
            "module_scripts": 0,
            "json_ld_scripts": 0,
            "tracking_scripts": 0,
            "analytics_scripts": 0,
        },
    }

    if not soup:
        return scripts_data

    # Find head element
    head = soup.find("head")
    if not head:
        return scripts_data

    # Extract all script tags from head
    script_tags = head.find_all("script")

    for script in script_tags:
        script_info = _analyze_script_tag(script, base_url)
        if script_info:
            scripts_data["head_scripts"].append(script_info)

    # Calculate summary statistics
    scripts_data["summary"] = _calculate_script_summary(scripts_data["head_scripts"])

    return scripts_data


def _analyze_script_tag(script_tag, base_url: str = "") -> Optional[Dict[str, Any]]:
    """Analyze a single script tag and extract relevant SEO information."""
    try:
        script_info = {
            "src": None,
            "type": None,
            "async": False,
            "defer": False,
            "crossorigin": None,
            "integrity": None,
            "referrerpolicy": None,
            "nomodule": False,
            "is_external": False,
            "is_inline": False,
            "is_json_ld": False,
            "domain": None,
            "script_category": "unknown",
            "content_preview": None,
            "size_estimate": 0,
        }

        # Extract src attribute
        src = script_tag.get("src")
        if src:
            script_info["src"] = src.strip()
            script_info["is_external"] = True

            # Resolve relative URLs
            if base_url and not src.startswith(("http://", "https://", "//")):
                try:
                    script_info["src"] = urljoin(base_url, src)
                except Exception:
                    pass

            # Extract domain from external scripts
            try:
                parsed = urlparse(script_info["src"])
                if parsed.netloc:
                    script_info["domain"] = parsed.netloc.lower()
            except Exception:
                pass
        else:
            script_info["is_inline"] = True

        # Extract type attribute
        script_type = script_tag.get("type")
        if script_type:
            script_info["type"] = script_type.strip()

            # Check for JSON-LD
            if script_type.lower() == "application/ld+json":
                script_info["is_json_ld"] = True

        # Extract loading attributes
        script_info["async"] = script_tag.has_attr("async")
        script_info["defer"] = script_tag.has_attr("defer")
        script_info["nomodule"] = script_tag.has_attr("nomodule")

        # Extract security attributes
        crossorigin = script_tag.get("crossorigin")
        if crossorigin:
            script_info["crossorigin"] = crossorigin.strip()

        integrity = script_tag.get("integrity")
        if integrity:
            script_info["integrity"] = integrity.strip()

        referrerpolicy = script_tag.get("referrerpolicy")
        if referrerpolicy:
            script_info["referrerpolicy"] = referrerpolicy.strip()

        # Analyze inline script content (for non-JSON-LD)
        if script_info["is_inline"] and not script_info["is_json_ld"]:
            content = script_tag.get_text()
            if content:
                content = content.strip()
                script_info["size_estimate"] = len(content)

                # Provide a preview of inline content (first 100 chars)
                if len(content) > 100:
                    script_info["content_preview"] = content[:100] + "..."
                else:
                    script_info["content_preview"] = content

        # Categorize script based on domain or content
        script_info["script_category"] = _categorize_script(script_info)

        return script_info

    except Exception:
        return None


def _categorize_script(script_info: Dict[str, Any]) -> str:
    """Categorize script based on domain, type, or content patterns."""

    # JSON-LD structured data
    if script_info.get("is_json_ld"):
        return "structured_data"

    # External script categorization by domain
    domain = script_info.get("domain", "").lower()
    if domain:
        # Analytics and tracking
        analytics_domains = [
            "google-analytics.com",
            "googletagmanager.com",
            "gtag",
            "ga.js",
            "facebook.net",
            "connect.facebook.net",
            "fbevents.js",
            "hotjar.com",
            "fullstory.com",
            "mixpanel.com",
            "segment.com",
            "amplitude.com",
            "intercom.io",
            "zendesk.com",
        ]

        # Advertising
        advertising_domains = [
            "googlesyndication.com",
            "doubleclick.net",
            "adsystem.amazon.com",
            "ads.yahoo.com",
            "bing.com",
            "outbrain.com",
            "taboola.com",
        ]

        # CDN and libraries
        cdn_domains = [
            "cdnjs.cloudflare.com",
            "unpkg.com",
            "jsdelivr.net",
            "ajax.googleapis.com",
            "code.jquery.com",
            "maxcdn.bootstrapcdn.com",
            "stackpath.bootstrapcdn.com",
        ]

        # Performance and monitoring
        performance_domains = [
            "newrelic.com",
            "datadoghq.com",
            "sentry.io",
            "bugsnag.com",
            "pingdom.net",
            "speedcurve.com",
        ]

        for analytics_domain in analytics_domains:
            if analytics_domain in domain:
                return "analytics"

        for ad_domain in advertising_domains:
            if ad_domain in domain:
                return "advertising"

        for cdn_domain in cdn_domains:
            if cdn_domain in domain:
                return "library_cdn"

        for perf_domain in performance_domains:
            if perf_domain in domain:
                return "performance"

        # Check if it's same domain as base
        # (This would require base domain comparison, simplified for now)
        return "external"

    # Inline script categorization by content patterns
    content = script_info.get("content_preview", "").lower()
    if content:
        if any(
            keyword in content
            for keyword in ["gtag", "ga(", "google-analytics", "_gaq"]
        ):
            return "analytics"
        elif any(keyword in content for keyword in ["fbq(", "facebook", "fb_pixel"]):
            return "social_tracking"
        elif any(keyword in content for keyword in ["dataLayer", "gtm"]):
            return "tag_manager"
        elif any(
            keyword in content
            for keyword in ["window.", "document.", "addEventListener"]
        ):
            return "dom_manipulation"

    return "unknown"


def _calculate_script_summary(scripts: List[Dict[str, Any]]) -> Dict[str, int]:
    """Calculate summary statistics for script analysis."""
    summary = {
        "total_scripts": len(scripts),
        "external_scripts": 0,
        "inline_scripts": 0,
        "async_scripts": 0,
        "defer_scripts": 0,
        "module_scripts": 0,
        "json_ld_scripts": 0,
        "tracking_scripts": 0,
        "analytics_scripts": 0,
    }

    for script in scripts:
        if script.get("is_external"):
            summary["external_scripts"] += 1
        if script.get("is_inline"):
            summary["inline_scripts"] += 1
        if script.get("async"):
            summary["async_scripts"] += 1
        if script.get("defer"):
            summary["defer_scripts"] += 1
        if script.get("type") == "module":
            summary["module_scripts"] += 1
        if script.get("is_json_ld"):
            summary["json_ld_scripts"] += 1

        category = script.get("script_category", "")
        if category in ["analytics", "social_tracking", "tag_manager"]:
            summary["tracking_scripts"] += 1
        if category == "analytics":
            summary["analytics_scripts"] += 1

    return summary


def extract_scripts(html: Optional[str], base_url: str = "") -> Dict[str, Any]:
    """
    Extract and analyze script tags from HTML head section.

    Returns comprehensive script analysis including:
    - All script tags from <head>
    - Loading attributes (async, defer)
    - Security attributes (integrity, crossorigin)
    - Script categorization (analytics, tracking, etc.)
    - Performance impact indicators
    """
    if not html:
        return {
            "head_scripts": [],
            "summary": {
                "total_scripts": 0,
                "external_scripts": 0,
                "inline_scripts": 0,
                "async_scripts": 0,
                "defer_scripts": 0,
                "module_scripts": 0,
                "json_ld_scripts": 0,
                "tracking_scripts": 0,
                "analytics_scripts": 0,
            },
        }

    try:
        from bs4 import BeautifulSoup  # type: ignore

        # lxml only: html.parser is quadratic on some malformed input.
        soup = BeautifulSoup(html, "lxml")
        if soup:
            return _extract_scripts_with_soup(soup, base_url)

    except Exception:
        pass

    # Return empty structure if parsing fails
    return {
        "head_scripts": [],
        "summary": {
            "total_scripts": 0,
            "external_scripts": 0,
            "inline_scripts": 0,
            "async_scripts": 0,
            "defer_scripts": 0,
            "module_scripts": 0,
            "json_ld_scripts": 0,
            "tracking_scripts": 0,
            "analytics_scripts": 0,
        },
    }
