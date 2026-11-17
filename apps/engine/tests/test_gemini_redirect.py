"""Contract tests for _resolve_gemini_redirect (header-read resolver).

The policy these pin: resolve a vertexaisearch grounding redirect by reading
the Location header from Google's endpoint only; the publisher is never
contacted (bot walls and slow origins on the publisher side would leave
citations unresolved, and publisher-side redirect chains can drift the
citation to a different domain than Gemini cited). Semantics are
best-effort: any failure returns the input URL.
"""

import pytest
import requests

from sleepwalker import ac_query
from sleepwalker.ac_query import (
    GEMINI_REDIRECT_HOST,
    GEMINI_REDIRECT_MAX_HOPS,
    _resolve_gemini_redirect,
)

REDIRECT = f"https://{GEMINI_REDIRECT_HOST}/grounding-api-redirect/TOKEN123"
PUBLISHER = "https://www.example.com/article"


class FakeResponse:
    def __init__(self, status_code, location=None):
        self.status_code = status_code
        self.headers = {} if location is None else {"Location": location}


class FakeHead:
    """Scripted stand-in for requests.head that records every call."""

    def __init__(self, outcomes):
        # Each outcome is a FakeResponse to return or an Exception to raise.
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def head(monkeypatch):
    """Install a scripted requests.head; the resolver imports requests lazily,
    so patching the module attribute reaches it."""

    def install(*outcomes):
        fake = FakeHead(outcomes)
        monkeypatch.setattr(requests, "head", fake)
        return fake

    return install


def test_non_gemini_url_passes_through_without_network(head):
    fake = head()  # would raise IndexError if called
    assert _resolve_gemini_redirect("https://example.com/x") == "https://example.com/x"
    assert _resolve_gemini_redirect("") == ""
    assert fake.calls == []


def test_302_returns_location_and_never_contacts_publisher(head):
    fake = head(FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    # Exactly one request, to Google, with redirects disabled: the publisher
    # host must never appear in any outgoing call.
    assert len(fake.calls) == 1
    called_url, kwargs = fake.calls[0]
    assert GEMINI_REDIRECT_HOST in called_url
    assert kwargs["allow_redirects"] is False
    assert "example.com" not in called_url


@pytest.mark.parametrize("status", [301, 303, 307, 308])
def test_all_redirect_statuses_accepted(head, status):
    fake = head(FakeResponse(status, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert len(fake.calls) == 1


def test_relative_location_is_joined_and_treated_as_google_hop(head):
    # A relative Location joins against the Google host, so it is another
    # Google-side hop (never a final answer, since host=google would break
    # matching); the resolver follows it and returns the eventual publisher.
    fake = head(FakeResponse(302, "/some/relative/path"), FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert fake.calls[1][0] == f"https://{GEMINI_REDIRECT_HOST}/some/relative/path"


def test_non_redirect_answer_keeps_input(head):
    # An expired/invalid token answers definitively (no Location): keep the
    # original URL, do not retry.
    fake = head(FakeResponse(200))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 1


def test_redirect_status_without_location_keeps_input(head):
    fake = head(FakeResponse(302))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 1


def test_error_status_keeps_input(head):
    fake = head(FakeResponse(404))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 1


def test_network_error_retries_once_then_succeeds(head):
    fake = head(requests.ConnectionError("blip"), FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert len(fake.calls) == 2


def test_network_error_twice_keeps_input(head):
    fake = head(requests.ConnectionError("down"), requests.Timeout("still down"))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 2


def test_chained_google_hop_is_followed_to_publisher(head):
    second = f"https://{GEMINI_REDIRECT_HOST}/grounding-api-redirect/TOKEN456"
    fake = head(FakeResponse(302, second), FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert [u for u, _ in fake.calls] == [REDIRECT, second]


def test_google_redirect_chain_gives_up_after_hop_cap_returns_input(head):
    # Distinct chained tokens, so this also catches a mutant returning the
    # last intermediate hop (`current`) instead of the original input.
    hops = [
        FakeResponse(302, f"https://{GEMINI_REDIRECT_HOST}/grounding-api-redirect/HOP{i}")
        for i in range(GEMINI_REDIRECT_MAX_HOPS)
    ]
    fake = head(*hops)
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == GEMINI_REDIRECT_MAX_HOPS


def test_timeout_is_bounded_on_every_call(head):
    fake = head(FakeResponse(302, PUBLISHER))
    _resolve_gemini_redirect(REDIRECT)
    _, kwargs = fake.calls[0]
    assert kwargs["timeout"] == ac_query.GEMINI_REDIRECT_TIMEOUT_SECONDS


def test_google_url_wrapper_hop_is_followed_not_returned(head):
    # A google.com/url-style wrapper in Location is Google-side, not a
    # publisher: it must be followed, never stored as a citation (it would
    # surface google.com in user-facing top-cited-domains).
    wrapper = "https://www.google.com/url?q=" + PUBLISHER
    fake = head(FakeResponse(302, wrapper), FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert fake.calls[1][0] == wrapper


def test_malformed_location_degrades_to_input_never_raises(head):
    # urljoin raises ValueError('Invalid IPv6 URL') on this; the blanket
    # except must contain it: one bad Location may cost one citation, never
    # abort the prompt batch (an escaping exception would kill the whole
    # platform result after tokens were billed).
    head(FakeResponse(302, "//[garbage"))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://files.example/x", "data:text/html,hi"])
def test_non_http_location_degrades_to_input(head, bad):
    # A resolved citation must always be http(s); any other scheme in the
    # Location header keeps the input.
    head(FakeResponse(302, bad))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT


@pytest.mark.parametrize(
    "google_publisher",
    [
        "https://sites.google.com/view/somebrand/home",
        "https://play.google.com/store/apps/details?id=com.example",
        "https://support.google.com/pixelphone/answer/1",
        "https://store.google.com/product/pixel",
    ],
)
def test_google_hosted_publisher_content_is_returned_not_followed(head, google_publisher):
    # Gemini legitimately cites Google-hosted publisher pages (for example on
    # play, store or support.google.com). Those are citations, not redirect
    # hops: returned as-is, with no second request.
    fake = head(FakeResponse(302, google_publisher))
    assert _resolve_gemini_redirect(REDIRECT) == google_publisher
    assert len(fake.calls) == 1


def test_publisher_url_mentioning_redirect_host_in_path_is_returned(head):
    # Hostname comparison, not substring: a publisher URL that merely
    # mentions the redirect host in its path is a citation, not a hop.
    mention = "https://example.com/why-vertexaisearch.cloud.google.com-matters"
    fake = head(FakeResponse(302, mention))
    assert _resolve_gemini_redirect(REDIRECT) == mention
    assert len(fake.calls) == 1


def test_transient_429_retries_once_then_succeeds(head):
    fake = head(FakeResponse(429), FakeResponse(302, PUBLISHER))
    assert _resolve_gemini_redirect(REDIRECT) == PUBLISHER
    assert len(fake.calls) == 2


def test_persistent_500_degrades_to_input_after_one_retry(head):
    fake = head(FakeResponse(500), FakeResponse(500))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 2


def test_mixed_429_then_network_error_degrades_after_two_calls(head):
    fake = head(FakeResponse(429), requests.ConnectionError("gone"))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 2


def test_mixed_network_error_then_429_degrades_after_two_calls(head):
    fake = head(requests.ConnectionError("blip"), FakeResponse(429))
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT
    assert len(fake.calls) == 2


def test_host_string_in_path_or_query_never_resolved_or_contacted(head):
    # The entry gate confirms the hostname, not a substring: publisher URLs
    # that mention the redirect host in path or query pass through untouched
    # with zero network calls.
    fake = head()  # any call would raise IndexError
    for u in (
        f"https://blog.example.com/about-{GEMINI_REDIRECT_HOST}-redirects",
        f"https://example.com/?ref={GEMINI_REDIRECT_HOST}",
    ):
        assert _resolve_gemini_redirect(u) == u
    assert fake.calls == []


def test_missing_requests_degrades_to_input(monkeypatch):
    # ac_query must work in environments without requests (deferred import);
    # the resolver degrades to returning the input instead of crashing.
    import sys

    monkeypatch.setitem(sys.modules, "requests", None)
    assert _resolve_gemini_redirect(REDIRECT) == REDIRECT


def test_resolve_citation_urls_dedups_and_preserves_order(monkeypatch):
    a = f"https://{GEMINI_REDIRECT_HOST}/grounding-api-redirect/AAA"
    b = f"https://{GEMINI_REDIRECT_HOST}/grounding-api-redirect/BBB"
    # Outcomes keyed by URL: the pool resolves unique citations on separate
    # threads, so a shared pop-in-order list would pair responses with URLs
    # by scheduling luck.
    by_url = {
        a: FakeResponse(302, "https://a.example/x"),
        b: FakeResponse(302, "https://b.example/y"),
    }
    calls = []

    def fake_head(url, **kwargs):
        calls.append(url)
        return by_url[url]

    monkeypatch.setattr(requests, "head", fake_head)
    resolved = ac_query._resolve_citation_urls([a, b, a, a, b])
    # One network call per unique citation; duplicates share the result and
    # the output preserves input order and length.
    assert sorted(calls) == sorted([a, b])
    assert resolved == [
        "https://a.example/x",
        "https://b.example/y",
        "https://a.example/x",
        "https://a.example/x",
        "https://b.example/y",
    ]


def test_resolve_citation_urls_empty_input():
    assert ac_query._resolve_citation_urls([]) == []
