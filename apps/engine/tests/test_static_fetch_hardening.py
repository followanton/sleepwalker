"""Hardening guarantees for the static (urllib) fetch path.

The static fetch is the primary extraction for all content actions, so it must
never hand compressed bytes to extraction as text, never read unbounded
bodies, and must recognize bot challenges it cannot solve.
"""

import gzip
import io
import time
import zlib

import pytest

import sleepwalker.fetchers as fetchers
from sleepwalker.ca_serializer import content_view_has_substance

@pytest.fixture
def brotli():
    return pytest.importorskip("brotli")

_HTML = b"<html><head><title>ok</title></head><body>hello world</body></html>"


def _read(body: bytes, headers: dict, deadline_offset: float = 30.0):
    return fetchers._read_body_capped(
        io.BytesIO(body), headers, time.monotonic() + deadline_offset
    )


def test_advertises_br_only_with_decoder():
    assert "gzip" in fetchers._STATIC_ACCEPT_ENCODING
    assert "deflate" in fetchers._STATIC_ACCEPT_ENCODING
    assert ("br" in fetchers._STATIC_ACCEPT_ENCODING) == (fetchers._brotli_mod is not None)
    assert fetchers._STATIC_ACCEPT_ENCODING == fetchers._build_accept_encoding()


def test_identity_body_passes_through():
    raw, err = _read(_HTML, {"Content-Type": "text/html"})
    assert err is None
    assert raw == _HTML


def test_gzip_body_decodes():
    raw, err = _read(gzip.compress(_HTML), {"Content-Encoding": "gzip", "Content-Type": "text/html"})
    assert err is None
    assert raw == _HTML


def test_deflate_body_decodes_both_wrappings():
    # zlib-wrapped deflate
    raw, err = _read(zlib.compress(_HTML), {"Content-Encoding": "deflate", "Content-Type": "text/html"})
    assert err is None and raw == _HTML
    # raw deflate (some servers send this)
    comp = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    raw_deflate = comp.compress(_HTML) + comp.flush()
    raw, err = _read(raw_deflate, {"Content-Encoding": "deflate", "Content-Type": "text/html"})
    assert err is None and raw == _HTML


def test_brotli_body_decodes(brotli):
    raw, err = _read(brotli.compress(_HTML), {"Content-Encoding": "br", "Content-Type": "text/html"})
    assert err is None
    assert raw == _HTML


def test_brotli_without_decoder_errors_instead_of_garbage(monkeypatch):
    monkeypatch.setattr(fetchers, "_brotli_mod", None)
    raw, err = _read(b"encoded-fixture", {"Content-Encoding": "br", "Content-Type": "text/html"})
    assert raw == b""
    assert err is not None and "brotli" in err.lower()
    # The production Accept-Encoding builder must not advertise br without a
    # decoder (tests the real function, not a rebuilt expression).
    assert "br" not in fetchers._build_accept_encoding()


def test_unknown_encoding_errors():
    raw, err = _read(_HTML, {"Content-Encoding": "zstd", "Content-Type": "text/html"})
    assert raw == b""
    assert err is not None and "zstd" in err


def test_binary_content_type_refused():
    raw, err = _read(b"\x89PNG....", {"Content-Type": "image/png"})
    assert raw == b""
    assert err is not None and "content-type" in err.lower()


def test_wire_read_is_capped(monkeypatch):
    monkeypatch.setattr(fetchers, "_MAX_FETCH_BYTES", 1024)
    big = b"x" * 10_000
    raw, err = _read(big, {"Content-Type": "text/html"})
    assert err is None
    assert len(raw) == 1024


def test_decompression_bomb_is_capped(monkeypatch):
    monkeypatch.setattr(fetchers, "_MAX_DECODED_BYTES", 2048)
    bomb = gzip.compress(b"\x00" * 1_000_000)  # ~1MB of zeros, tiny gzip
    raw, err = _read(bomb, {"Content-Encoding": "gzip", "Content-Type": "text/html"})
    assert err is None
    assert raw == b"\x00" * 2048


def test_brotli_bomb_is_capped(monkeypatch, brotli):
    monkeypatch.setattr(fetchers, "_MAX_DECODED_BYTES", 2048)
    bomb = brotli.compress(b"\x00" * 1_000_000)
    raw, err = _read(bomb, {"Content-Encoding": "br", "Content-Type": "text/html"})
    assert err is None
    assert raw == b"\x00" * 2048


def test_brotli_bomb_bounds_peak_memory(brotli):
    """Bound Python-tracked allocations; native decoder memory is not measured."""
    import tracemalloc

    bomb = brotli.compress(b"\x00" * (256 * 1024 * 1024))  # decodes to 256MB
    tracemalloc.start()
    out = fetchers._brotli_decompress_capped(bomb, 2048)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(out) == 2048
    assert peak < 16 * 1024 * 1024, f"peak allocation {peak/1e6:.0f}MB: bomb expanded before the cap"


def test_multi_member_gzip_decodes_fully():
    """gzip.decompress semantics: all members of a concatenated stream."""
    body = gzip.compress(b"<html><body>first half ") + gzip.compress(b"second half</body></html>")
    raw, err = _read(body, {"Content-Encoding": "gzip", "Content-Type": "text/html"})
    assert err is None
    assert raw == b"<html><body>first half second half</body></html>"


def test_expired_deadline_returns_error_not_hang():
    raw, err = fetchers._read_body_capped(
        io.BytesIO(_HTML), {"Content-Type": "text/html"}, time.monotonic() - 1
    )
    assert raw == b""
    assert err is not None and "deadline" in err.lower()


# --- challenge detector precision ---


def test_detects_cloudflare_interstitial_options_any_status():
    # _cf_chl_opt only exists on the interstitial itself, so it may fire on 200.
    html = "<html><script>window._cf_chl_opt={cvId: '3'};</script></html>"
    detected, vendor = fetchers.detect_static_challenge(html, 200, {})
    assert detected is True and vendor == "cloudflare"


def test_challenge_platform_script_requires_blocked_status():
    # Cloudflare JS detections inject this script into normal 200 pages of
    # protected sites; only treat it as a challenge on a blocked status.
    html = "<html><script src='/cdn-cgi/challenge-platform/h/b/scripts/jsd/main.js'></script><body>Real content</body></html>"
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)
    detected, vendor = fetchers.detect_static_challenge(html, 403, {})
    assert detected is True and vendor == "cloudflare"


def test_turnstile_widget_on_normal_page_not_flagged():
    # Turnstile widgets live on ordinary signup forms; a 200 page using one
    # is not an interstitial.
    html = (
        "<html><body><h1>Create your account</h1>"
        "<div class='cf-turnstile' data-sitekey='x'></div>"
        "<script src='https://challenges.cloudflare.com/turnstile/v0/api.js'></script>"
        "</body></html>"
    )
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)
    detected, vendor = fetchers.detect_static_challenge(html, 403, {})
    assert detected is True and vendor == "cloudflare"


def test_detects_just_a_moment_title_with_cf_fingerprint():
    html = (
        "<html><head><title>Just a moment...</title></head>"
        "<body><script src='/cdn-cgi/challenge-platform/x'></script></body></html>"
    )
    detected, vendor = fetchers.detect_static_challenge(html, 200, {})
    assert detected is True and vendor == "cloudflare"


def test_just_a_moment_title_without_cf_fingerprint_not_flagged():
    # A song or article page titled "Just a Moment" is not a challenge.
    html = "<html><head><title>Just a Moment - lyrics</title></head><body>verse</body></html>"
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)


def test_just_a_moment_on_cf_proxied_site_not_flagged():
    # Cloudflare injects /cdn-cgi/ assets (email obfuscation, rocket-loader)
    # into ordinary 200 pages of every proxied site; that alone must not turn
    # a 'Just a moment...' article title into a challenge verdict.
    html = (
        "<html><head><title>Just a moment of silence - our tribute</title></head>"
        "<body><a href='/cdn-cgi/l/email-protection'>contact</a>"
        "<script src='/cdn-cgi/scripts/5c5dd728/cloudflare-static/email-decode.min.js'></script>"
        "<p>Remembering our founder.</p></body></html>"
    )
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)


def test_detects_cf_mitigated_header_without_html():
    detected, vendor = fetchers.detect_static_challenge(None, 403, {"CF-Mitigated": "challenge"})
    assert detected is True and vendor == "cloudflare"


def test_generic_captcha_requires_blocked_status():
    html = "<html><body><div class='g-recaptcha'></div>Log in</body></html>"
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)
    detected, vendor = fetchers.detect_static_challenge(html, 403, {})
    assert detected is True and vendor == "recaptcha"


def test_benign_vendor_mentions_not_flagged():
    html = (
        "<html><head><title>How we use Cloudflare</title></head>"
        "<body><p>Please wait for our launch. DDoS protection matters.</p></body></html>"
    )
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)


def test_short_pages_not_flagged():
    # The old detector flagged any page under 1000 chars; this one must not.
    html = "<html><head><title>Hi</title></head><body>tiny</body></html>"
    assert fetchers.detect_static_challenge(html, 200, {}) == (False, None)


# --- content view substance guard ---


def test_stub_content_view_has_no_substance():
    stub = "## Page: (no title)\nURL: https://www.some-quite-long-domain.example/deep/path\n"
    assert content_view_has_substance(stub) is False


def test_empty_content_view_has_no_substance():
    assert content_view_has_substance("") is False
    assert content_view_has_substance(None) is False


def test_real_content_view_has_substance():
    view = (
        "## Page: AI Visibility Engine\n"
        "URL: https://example.com\n"
        "Description: Monitor how AI assistants see your site.\n\n"
        "### Body Content (42 words)\n- Sleepwalker watches your pages.\n"
    )
    assert content_view_has_substance(view) is True


def test_min_chars_scales_the_substance_bar():
    # A bare title is enough for serialize (any content) but not for
    # scoring/trends/prompts, which keep their historical 50-char minimum.
    title_only = "## Page: Welcome\nURL: https://example.com/a/very/long/path/that/inflates/length\n"
    assert content_view_has_substance(title_only) is True
    assert content_view_has_substance(title_only, min_chars=50) is False
