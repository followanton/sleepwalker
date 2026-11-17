"""Guarantees for the static (browserless) content-extraction path.

Content Intelligence, serialize, prompt suggestion, trends and scoring all call
process_url, which fetches a page with one plain HTTP(S) request and never
starts a browser. These tests pin that contract at the run_url/process_url
layer (offline: the fetcher is monkeypatched).
"""

import os

import pytest
import sleepwalker.url_safety as url_safety
import sleepwalker.runner.run_url as run_url_mod
from sleepwalker.core import process_url
from sleepwalker.state_manager import state_manager

_CANNED_HTML = (
    "<html><head><title>Test Page</title>"
    "<meta name='description' content='desc'></head>"
    "<body><main><h1>Heading</h1><p>Some body content here.</p>"
    "<a href='https://example.com/x'>link</a></main></body></html>"
)

_CHALLENGE_HTML = (
    "<html><head><title>Just a moment...</title></head>"
    "<body><script src='/cdn-cgi/challenge-platform/h/b/orchestrate'></script>"
    "Enable JavaScript and cookies to continue</body></html>"
)


@pytest.fixture(autouse=True)
def public_dns_fixture(monkeypatch):
    monkeypatch.setattr(url_safety, "_resolve_host", lambda host, port: ["93.184.216.34"])


def _set_raw_trace(url, status=200, headers=None):
    state_manager.clear_traces()
    state_manager.set_ssr_raw_trace(
        {
            "final_url": url,
            "status": status,
            "redirect_chain": [],
            "headers": headers or {"Content-Type": "text/html"},
        }
    )


def _canned_fetch(calls=None, html=_CANNED_HTML, status=200, headers=None):
    def static_fetch(url, **kwargs):
        if calls is not None:
            calls.append(kwargs)
        _set_raw_trace(url, status=status, headers=headers)
        return html, None, None, None

    return static_fetch


def test_static_extraction_fetches_the_page_once(monkeypatch):
    calls = []
    monkeypatch.setattr(
        run_url_mod,
        "fetch_ssr_html",
        _canned_fetch(calls, headers={"Content-Type": "text/html", "X-Robots-Tag": "noindex"}),
    )

    result = process_url("https://example.com", {}, False, extraction_mode="ssr_only")

    assert len(calls) == 1, "the page must be fetched exactly once"
    ssr = result.get("ssr") or {}
    assert ssr, "static extraction produced no ssr block"
    assert "csr" not in result
    assert (ssr.get("metacontent") or {}).get("title") == "Test Page"
    assert ssr.get("http_status") == 200
    assert ssr.get("challenge_detected") is False
    # Header analysis reuses the response headers recorded by that one fetch.
    assert result["headers"]["robots"] == "noindex"
    assert result["summary"]["has_ssr"] is True
    assert result["summary"]["has_csr"] is False


def test_static_path_detects_bot_challenge(monkeypatch):
    """A challenge interstitial must be flagged, never passed off as content."""
    monkeypatch.setattr(
        run_url_mod,
        "fetch_ssr_html",
        _canned_fetch(html=_CHALLENGE_HTML, status=403, headers={"Server": "cloudflare"}),
    )

    result = process_url("https://example.com", {}, False, extraction_mode="ssr_only")

    ssr = result.get("ssr") or {}
    assert ssr.get("challenge_detected") is True
    assert ssr.get("challenge_vendor") == "cloudflare"
    assert (result.get("summary") or {}).get("challenge_detected") is True


def test_static_path_does_not_flag_benign_pages(monkeypatch):
    """Prose mentions of vendors or short pages must not trip the detector."""
    benign = (
        "<html><head><title>Our stack</title></head><body>"
        "<p>We use Cloudflare as a CDN. Please wait for our launch!</p>"
        "</body></html>"
    )
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch(html=benign))

    result = process_url("https://example.com", {}, False, extraction_mode="ssr_only")

    assert (result.get("ssr") or {}).get("challenge_detected") is False


def test_browser_rendering_is_rejected(monkeypatch):
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch())
    with pytest.raises(ValueError, match="Browser rendering is not supported"):
        process_url("https://example.com", {}, False, allow_browser=True)


@pytest.mark.parametrize("mode", ["full", "csr_only", "headers_only", "title_only", "sitemaps_only"])
def test_only_static_extraction_mode_is_supported(monkeypatch, mode):
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch())
    with pytest.raises(ValueError, match="Invalid extraction_mode"):
        process_url("https://example.com", {}, False, extraction_mode=mode)


def test_engine_compatibility_options_are_accepted(monkeypatch):
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch())
    result = process_url(
        "https://example.com",
        {"rulesets": []},
        False,
        ssr_profile="viewsource",
        resource_policy="full",
        extraction_mode="ssr_only",
        allow_browser=False,
        csr_timeout_ms=40000,
        csr_wait_ms=800,
        handshake=True,
        test_id=None,
        run_dir=None,
        referer=None,
    )
    assert result["extraction_mode"] == "ssr_only"


def test_defaults_never_write_into_the_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch())

    result = process_url("https://example.com", rules={}, extraction_mode="ssr_only")

    assert "run_dir" not in result
    assert list(tmp_path.iterdir()) == []


def test_referer_comes_from_sleepwalker_referer(monkeypatch):
    calls = []
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch(calls))

    monkeypatch.delenv("SLEEPWALKER_REFERER", raising=False)
    process_url("https://example.com", {}, False)
    assert calls[-1]["referer"] is None

    monkeypatch.setenv("SLEEPWALKER_REFERER", "https://referer.example/")
    process_url("https://example.com", {}, False)
    assert calls[-1]["referer"] == "https://referer.example/"

    process_url("https://example.com", {}, False, referer="https://explicit.example/")
    assert calls[-1]["referer"] == "https://explicit.example/"


def test_fetch_sends_referer_only_when_configured(monkeypatch):
    from sleepwalker import fetchers

    sent = []

    class _Opener:
        def open(self, request, timeout=None):
            sent.append(dict(request.header_items()))
            raise fetchers.URLError("offline test")

    monkeypatch.setattr(fetchers, "public_http_opener", lambda *handlers: _Opener())

    fetchers.fetch_ssr_html("https://example.com/", profile="viewsource")
    fetchers.fetch_ssr_html("https://example.com/", profile="viewsource", referer="https://referer.example/")

    assert "Referer" not in sent[0]
    assert sent[1]["Referer"] == "https://referer.example/"
    for headers in sent:
        assert "sleepwalker.ai" not in " ".join(headers.values()).lower()


def test_run_files_stay_inside_the_run_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(run_url_mod, "fetch_ssr_html", _canned_fetch())
    base = tmp_path / "runs"

    result = process_url(
        "https://example.com/page",
        {},
        True,
        extraction_mode="ssr_only",
        run_dir=str(base),
        test_id="../../escape/../..",
    )

    run_dir = result["run_dir"]
    assert os.path.realpath(run_dir).startswith(os.path.realpath(base) + os.sep)
    assert result["artifacts_saved"] is True
    written = {path.name for path in (tmp_path).rglob("*") if path.is_file()}
    assert {"combined_results.json", "results_ssr.json", "run_metadata.json", "example.com_ssr.html"} <= written
    assert not (tmp_path / "escape").exists()
