"""Fetched pages must never make extraction super-linear.

Pages and response headers are controlled by whoever runs the target site.
Each scan below used to backtrack quadratically on crafted input (a few
megabytes took minutes to days), which stalls the whole engine process. The
inputs are multi-megabyte and each check must finish well under 2 seconds.
"""

import random
import re
import time

import pytest

import sleepwalker.runner.run_url as run_url_mod
import sleepwalker.url_safety as url_safety
from sleepwalker import fetchers, parsers
from sleepwalker.core import process_url
from sleepwalker.extractors import headers as header_extractor
from sleepwalker.extractors.normalize import _clean_robots_value, collapse_directive_whitespace
from sleepwalker.extractors.shared_parser import extract_all_with_shared_parser
from sleepwalker.state_manager import state_manager

MB = 1024 * 1024
BUDGET_SECONDS = 2.0


def _timed(fn, *args):
    start = time.perf_counter()
    result = fn(*args)
    return result, time.perf_counter() - start


def _repeat(unit: str, size: int) -> str:
    return unit * (size // len(unit))


@pytest.mark.parametrize(
    "unit",
    ["<meta", "<link", "<meta name='robots' content='", "<link rel='canonical' href='"],
)
def test_head_tag_scans_stay_linear(unit):
    html = _repeat(unit, 8 * MB)
    for fn in (
        lambda h: parsers.extract_meta_by_name(h, "robots"),
        parsers.extract_canonical,
        parsers.extract_meta_robots,
    ):
        _, elapsed = _timed(fn, html)
        assert elapsed < BUDGET_SECONDS, f"{unit!r}: {elapsed:.2f}s"


@pytest.mark.parametrize("unit", ["<title", "<title>", "<title x='"])
def test_challenge_title_scan_stays_linear(unit):
    html = _repeat(unit, 4 * MB)
    (detected, _vendor), elapsed = _timed(fetchers.detect_static_challenge, html, 403)
    assert detected is False
    assert elapsed < BUDGET_SECONDS, f"{unit!r}: {elapsed:.2f}s"


def test_challenge_title_is_still_found():
    html = "<html><head><title>Attention Required! | Cloudflare</title></head></html>"
    assert fetchers.detect_static_challenge(html, 200) == (True, "cloudflare")
    page = "<html><head><title>Just a moment...</title></head><body>_cf_chl</body></html>"
    assert fetchers.detect_static_challenge(page, 503)[0] is True


@pytest.mark.parametrize("value", ["<" * 65536, "<a>;rel=" + " " * 65536, '<a>; rel="' * 6000])
def test_link_header_parsing_stays_linear(value):
    for fn in (fetchers._parse_link_header_for_canonical, header_extractor._parse_link_header_for_canonical):
        _, elapsed = _timed(fn, value)
        assert elapsed < BUDGET_SECONDS, f"{fn.__module__}: {elapsed:.2f}s"


def test_link_header_canonical_is_still_found():
    value = '<https://example.com/a>; rel="preload", <https://example.com/b>; rel="canonical"'
    assert fetchers._parse_link_header_for_canonical(value) == "https://example.com/b"
    assert header_extractor._parse_link_header_for_canonical(
        '<https://example.com/b>; rel="canonical"'
    ) == "https://example.com/b"


def test_robots_value_cleanup_stays_linear():
    value = "noindex" + " " * (4 * MB) + "x"
    for fn in (_clean_robots_value, header_extractor._clean_robots_value):
        result, elapsed = _timed(fn, value)
        assert result == "noindex x"
        assert elapsed < BUDGET_SECONDS, f"{fn.__module__}: {elapsed:.2f}s"


def test_collapse_directive_whitespace_matches_the_regex_it_replaced():
    def regex_version(v: str) -> str:
        v = re.sub(r"\s*,\s*", ", ", v)
        return re.sub(r"\s+", " ", v).strip()

    rng = random.Random(20261117)
    characters = ["a", "b", ",", " ", "\t", "\n", "\u00a0", "\u2003", "-", ":"]
    for _ in range(5000):
        value = "".join(rng.choice(characters) for _ in range(rng.randint(0, 24)))
        assert collapse_directive_whitespace(value) == regex_version(value), repr(value)


@pytest.mark.parametrize("unit", ["<meta", "<link", "<a b='", "<!--", "<title"])
def test_shared_parser_never_uses_quadratic_html_parser(unit):
    # Python's html.parser needs minutes for a few megabytes of these inputs;
    # lxml handles them in milliseconds.
    html = _repeat(unit, 2 * MB)
    _, elapsed = _timed(extract_all_with_shared_parser, html, "https://example.com/")
    assert elapsed < BUDGET_SECONDS, f"{unit!r}: {elapsed:.2f}s"


@pytest.mark.parametrize("unit", ["<meta", "<link", "<a b='", "<!--"])
def test_full_static_extraction_stays_fast_on_crafted_pages(monkeypatch, unit):
    monkeypatch.setattr(url_safety, "_resolve_host", lambda host, port: ["93.184.216.34"])
    html = _repeat(unit, 2 * MB)

    def fake_fetch(url, **kwargs):
        state_manager.clear_traces()
        state_manager.set_ssr_raw_trace(
            {
                "final_url": url,
                "status": 200,
                "redirect_chain": [],
                "headers": {
                    "Content-Type": "text/html",
                    "Link": "<" * 60000,
                    "X-Robots-Tag": "noindex" + " " * 60000 + "x",
                },
            }
        )
        return html, None, None, None

    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", fake_fetch)
    result, elapsed = _timed(
        lambda: process_url("https://example.com/", {}, False, extraction_mode="ssr_only")
    )
    assert result["ssr"]["http_status"] == 200
    assert elapsed < BUDGET_SECONDS, f"{unit!r}: {elapsed:.2f}s"
