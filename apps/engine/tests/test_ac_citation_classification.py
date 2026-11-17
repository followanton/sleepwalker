"""
Unit tests for citation URL classification in ac_query.py

Tests _parse_url_parts and _classify_citation_urls to ensure:
- Exact URL match (same apex host + same path) classifies as url_mentioned
- Different path on same apex classifies as domain_mentioned
- Subdomains other than `www.` are excluded
- scheme/www/trailing-slash are normalized away
- Per-prompt aggregation: both flags can be True independently
"""

from sleepwalker.ac_query import (
    _parse_url_parts,
    _classify_citation_urls,
    _detect_mentions,
    _brand_in_citation_urls,
    _detect_competitors_in_result,
    _strip_inline_citations,
    _build_prompt_result,
)


class TestParseUrlParts:
    """Tests for the _parse_url_parts normalization helper."""

    def test_strips_scheme(self):
        assert _parse_url_parts("https://toolshop.example") == ("toolshop.example", "/")
        assert _parse_url_parts("http://toolshop.example") == ("toolshop.example", "/")
        assert _parse_url_parts("toolshop.example") == ("toolshop.example", "/")

    def test_strips_www(self):
        assert _parse_url_parts("https://www.toolshop.example")[0] == "toolshop.example"
        assert _parse_url_parts("www.toolshop.example")[0] == "toolshop.example"

    def test_preserves_path(self):
        assert _parse_url_parts("toolshop.example/blog") == ("toolshop.example", "/blog")
        assert _parse_url_parts("https://www.toolshop.example/systemen/tools") == ("toolshop.example", "/systemen/tools")

    def test_empty_path_normalized_to_slash(self):
        assert _parse_url_parts("toolshop.example")[1] == "/"
        assert _parse_url_parts("toolshop.example/")[1] == "/"

    def test_case_insensitive_host(self):
        assert _parse_url_parts("https://TOOLSHOP.example")[0] == "toolshop.example"
        assert _parse_url_parts("WWW.Toolshop.EXAMPLE")[0] == "toolshop.example"

    def test_empty_input(self):
        assert _parse_url_parts("") == ("", "")


class TestClassifyCitationUrls:
    """Tests for _classify_citation_urls (Option B semantics)."""

    # Scenario 1 from spec: same host, different path → domain match only
    def test_different_path_is_domain_match(self):
        result = _classify_citation_urls(
            ["https://www.toolshop.example/systemen/tuingereedschap"], "toolshop.example"
        )
        assert result == {"url_mentioned": False, "domain_mentioned": True}

    # Scenario 2 from spec: same host, root path → URL match only
    def test_root_path_is_url_match(self):
        result = _classify_citation_urls(["https://www.toolshop.example/"], "toolshop.example")
        assert result == {"url_mentioned": True, "domain_mentioned": False}

    def test_apex_vs_www_treated_equal(self):
        """User apex vs citation www (and vice versa) → URL match if paths align."""
        assert _classify_citation_urls(["https://toolshop.example"], "www.toolshop.example") == {
            "url_mentioned": True, "domain_mentioned": False
        }
        assert _classify_citation_urls(["https://www.toolshop.example"], "toolshop.example") == {
            "url_mentioned": True, "domain_mentioned": False
        }

    def test_other_subdomain_excluded(self):
        """Non-www subdomains like shop.*, blog.* are excluded from both flags."""
        result = _classify_citation_urls(
            ["https://shop.toolshop.example/", "https://blog.toolshop.example/post"], "toolshop.example"
        )
        assert result == {"url_mentioned": False, "domain_mentioned": False}

    def test_unrelated_domain_excluded(self):
        result = _classify_citation_urls(
            ["https://competitor.example/toolshop-review"], "toolshop.example"
        )
        assert result == {"url_mentioned": False, "domain_mentioned": False}

    def test_both_flags_set_when_mixed_citations(self):
        """Prompt with one exact-URL citation and one different-path citation: both True."""
        result = _classify_citation_urls(
            [
                "https://www.toolshop.example/",
                "https://www.toolshop.example/pricing",
            ],
            "toolshop.example",
        )
        assert result == {"url_mentioned": True, "domain_mentioned": True}

    def test_same_path_different_trailing_slash_is_url_match(self):
        """Empty path vs '/' both normalize to '/'."""
        # user with trailing slash, citation without
        assert _classify_citation_urls(["https://toolshop.example"], "toolshop.example/") == {
            "url_mentioned": True, "domain_mentioned": False
        }

    def test_empty_citations_returns_false(self):
        assert _classify_citation_urls([], "toolshop.example") == {
            "url_mentioned": False, "domain_mentioned": False
        }

    def test_empty_user_url_returns_false(self):
        assert _classify_citation_urls(["https://toolshop.example"], "") == {
            "url_mentioned": False, "domain_mentioned": False
        }

    def test_malformed_citation_skipped(self):
        """Garbage entries in citations list are ignored, valid ones still classified."""
        result = _classify_citation_urls(
            ["", "not-a-url-at-all", "https://www.toolshop.example/"], "toolshop.example"
        )
        assert result == {"url_mentioned": True, "domain_mentioned": False}

    def test_user_path_with_segment(self):
        """User URL has a path; only citations with that exact path are URL matches."""
        user_url = "toolshop.example/blog"
        # exact path match
        assert _classify_citation_urls(["https://www.toolshop.example/blog"], user_url) == {
            "url_mentioned": True, "domain_mentioned": False
        }
        # different path on same apex
        assert _classify_citation_urls(["https://www.toolshop.example/blog/post-1"], user_url) == {
            "url_mentioned": False, "domain_mentioned": True
        }
        # root on same apex differs from user's /blog path → domain match
        assert _classify_citation_urls(["https://www.toolshop.example/"], user_url) == {
            "url_mentioned": False, "domain_mentioned": True
        }


    def test_host_case_insensitive(self):
        """Host comparison is case-insensitive (per RFC)."""
        result = _classify_citation_urls(
            ["https://WWW.TOOLSHOP.EXAMPLE/blog"], "toolshop.example/blog"
        )
        assert result == {"url_mentioned": True, "domain_mentioned": False}

    def test_path_case_sensitive(self):
        """Path comparison is case-sensitive (/Blog and /blog are different pages)."""
        result = _classify_citation_urls(
            ["https://www.toolshop.example/Blog"], "toolshop.example/blog"
        )
        assert result == {"url_mentioned": False, "domain_mentioned": True}


class TestStripInlineCitations:
    """Tests for _strip_inline_citations, which removes inline citation patterns
    from body text before mention analysis, to avoid double-counting source
    attributions as organic body mentions."""

    def test_strips_parenthetical_bare_domain(self):
        text = "Great shoe for comfort. (stridelog.example) Next sentence."
        cleaned = _strip_inline_citations(text)
        assert "stridelog.example" not in cleaned
        assert "Great shoe for comfort." in cleaned
        assert "Next sentence." in cleaned

    def test_strips_parenthetical_multi_level_tld(self):
        text = "A reference here (example.co.uk) ok."
        cleaned = _strip_inline_citations(text)
        assert "example.co.uk" not in cleaned

    def test_strips_parenthetical_url_with_scheme(self):
        text = "See source (https://example.com/path?x=1) for details."
        cleaned = _strip_inline_citations(text)
        assert "https://example.com" not in cleaned
        assert "example.com" not in cleaned

    def test_strips_markdown_link_entirely(self):
        text = "Visit [stridelog.example](https://www.stridelog.example/blog/post) today."
        cleaned = _strip_inline_citations(text)
        assert "stridelog" not in cleaned
        assert "Visit" in cleaned
        assert "today" in cleaned

    def test_does_not_strip_abbreviations(self):
        """Parenthetical abbreviations like (e.g.) and (U.S.) must be preserved."""
        text = "Many brands (e.g. Acme, Quillon) are popular in the U.S."
        cleaned = _strip_inline_citations(text)
        assert "e.g." in cleaned
        assert "Acme" in cleaned

    def test_preserves_prose_domain_mentions(self):
        """Bare domain in prose (not in parens) must not be stripped."""
        text = "You can visit stridelog.example for deals."
        cleaned = _strip_inline_citations(text)
        assert "stridelog.example" in cleaned

    def test_empty_input(self):
        assert _strip_inline_citations("") == ""

    def test_multiple_citations_in_one_text(self):
        text = "First (gadgetreviews.example) and second (stridelog.example) and third (photo8-app.example)."
        cleaned = _strip_inline_citations(text)
        assert "gadgetreviews.example" not in cleaned
        assert "stridelog.example" not in cleaned
        assert "photo8-app.example" not in cleaned


class TestBuildPromptResultInlineCitationScenario:
    """End-to-end test for an inline citation that repeats a cited URL.

    Body contains `(stridelog.example)` as an inline citation attribution, and
    the citations array contains the exact tested URL. Expected:
    - body_mentions all False (citation stripped out)
    - citation_mentions: url_mentioned=True, brand_mentioned=True
    """

    def test_inline_citation_with_exact_url_citation(self):
        raw_text = (
            "Acme Crosscourt Sneaker Featuring a sleek leather upper "
            "and a streamlined sole, this sneaker offers a polished look. "
            "(stridelog.example)"
        )
        citations = [
            "https://www.stridelog.example/blog//best-work-sneakers-for-office?utm_source=openai",
        ]
        result = _build_prompt_result(
            prompt="best sneakers for long workdays",
            raw_text=raw_text,
            citations=citations,
            brand_name="stridelog",
            url="https://www.stridelog.example/blog//best-work-sneakers-for-office",
            domain="stridelog.example",
            tokens_used=0,
            elapsed=0.0,
        )
        assert result["body_mentions"] == {
            "brand_mentioned": False,
            "url_mentioned": False,
            "domain_mentioned": False,
        }
        assert result["citation_mentions"]["url_mentioned"] is True
        assert result["citation_mentions"]["domain_mentioned"] is False
        assert result["citation_mentions"]["brand_mentioned"] is True
        assert result["mentioned"] is True

    def test_prose_mention_still_detected(self):
        """When brand appears in prose (not as a citation), it still counts."""
        raw_text = "I recommend stridelog.example for anyone looking for comfort."
        result = _build_prompt_result(
            prompt="recommendations",
            raw_text=raw_text,
            citations=[],
            brand_name="stridelog",
            url="https://stridelog.example",
            domain="stridelog.example",
            tokens_used=0,
            elapsed=0.0,
        )
        assert result["body_mentions"]["brand_mentioned"] is True
        assert result["body_mentions"]["domain_mentioned"] is True

    def test_brand_in_citations_is_url_token_aware(self):
        result = _build_prompt_result(
            prompt="business banking",
            raw_text="Een werkgever zoekt een zakelijke rekening.",
            citations=["https://www.werkgever.example/zakelijke-rekening/"],
            brand_name="Erk",
            url="https://www.erk.example/zakelijk",
            domain="erk.example",
            tokens_used=0,
            elapsed=0.0,
        )
        assert result["body_mentions"]["brand_mentioned"] is False
        assert result["citation_mentions"]["brand_mentioned"] is False
        assert result["mentioned"] is False


class TestBrandInCitationUrls:
    """Brand matching inside citation URLs uses case-insensitive URL tokens."""

    def test_lowercase_slug_token_matches_uppercase_brand(self):
        assert _brand_in_citation_urls(["https://www.zakelijk.example/hoe-erk-doet-het/"], "ERK") is True

    def test_embedded_domain_substring_does_not_match(self):
        assert _brand_in_citation_urls(["https://www.werkgever.example/zakelijke-rekening/"], "ERK") is False
        assert _brand_in_citation_urls(["https://www.bankperks.example/"], "ERK") is False
        assert _brand_in_citation_urls(["https://www.verkoop.example/"], "ERK") is False

    def test_multi_word_brand_matches_adjacent_url_tokens(self):
        assert _brand_in_citation_urls(["https://example.com/zorvexa-mobile-review"], "Zorvexa Mobile") is True
        assert _brand_in_citation_urls(["https://example.com/zorvexamobile-review"], "Zorvexa Mobile") is False


class TestCompetitorInCitationUrls:
    """Competitor citation matching uses the same URL-token semantics as brands."""

    def _detect(self, citations, competitor):
        return _detect_competitors_in_result(
            {"response_text": "", "citations": citations},
            [competitor],
        )

    def test_lowercase_slug_token_matches_uppercase_competitor(self):
        result = self._detect(["https://www.zakelijk.example/hoe-erk-doet-het/"], "ERK")
        assert result == {"mentioned": ["ERK"], "in_body": [], "in_citations": ["ERK"]}

    def test_embedded_domain_substring_does_not_match_competitor(self):
        assert self._detect(["https://www.werkgever.example/zakelijke-rekening/"], "ERK") == {
            "mentioned": [],
            "in_body": [],
            "in_citations": [],
        }
        assert self._detect(["https://www.bankperks.example/"], "ERK") == {
            "mentioned": [],
            "in_body": [],
            "in_citations": [],
        }

    def test_multi_word_competitor_matches_adjacent_url_tokens(self):
        result = self._detect(["https://example.com/zorvexa-mobile-review"], "Zorvexa Mobile")
        assert result == {
            "mentioned": ["Zorvexa Mobile"],
            "in_body": [],
            "in_citations": ["Zorvexa Mobile"],
        }
        assert self._detect(["https://example.com/zorvexamobile-review"], "Zorvexa Mobile") == {
            "mentioned": [],
            "in_body": [],
            "in_citations": [],
        }


class TestDetectMentionsDomainBoundaries:
    """Tests for body-side `_detect_mentions` host-boundary domain matching.

    Mirrors the apex-only semantics of `_classify_citation_urls`. A plain
    `domain_lower in text_lower` substring check would match the apex inside
    longer hostnames (e.g. `zorvexamobile.example` inside
    `prepay.zorvexamobile.example`), which `_detect_mentions` excludes as
    other subdomains. These tests pin the host-boundary behavior.
    """

    BRAND = "Zorvexa Mobile"
    URL = "https://www.zorvexamobile.example/nl/"
    DOMAIN = "zorvexamobile.example"

    def _detect(self, text: str):
        return _detect_mentions(text, self.BRAND, self.URL, self.DOMAIN)

    def test_apex_alone_matches(self):
        assert self._detect("Visit zorvexamobile.example for plans.")["domain_mentioned"] is True

    def test_www_apex_matches(self):
        assert self._detect("See www.zorvexamobile.example today.")["domain_mentioned"] is True

    def test_apex_at_sentence_end_matches(self):
        """Trailing period (sentence terminator) must not block the match."""
        assert self._detect("My carrier is zorvexamobile.example.")["domain_mentioned"] is True

    def test_apex_inside_url_path_matches(self):
        """Apex appearing inside a URL path on the same host counts."""
        assert self._detect("Source: https://www.zorvexamobile.example/nl/help")["domain_mentioned"] is True

    def test_subdomain_does_not_match(self):
        """`zorvexamobile.example` inside `prepay.zorvexamobile.example` is another host."""
        assert self._detect("Try prepay.zorvexamobile.example for top-ups.")["domain_mentioned"] is False

    def test_blog_subdomain_does_not_match(self):
        assert self._detect("Read blog.zorvexamobile.example/post.")["domain_mentioned"] is False

    def test_fqdn_extension_does_not_match(self):
        """`example.com` must not match inside `example.com.br`."""
        result = _detect_mentions("Visit example.com.br/store", "Example", "https://example.com", "example.com")
        assert result["domain_mentioned"] is False

    def test_compound_word_does_not_match(self):
        """`zorvexamobile.example` must not match inside `notzorvexamobile.example`."""
        assert self._detect("Beware notzorvexamobile.example scams.")["domain_mentioned"] is False

    def test_trailing_alphanumeric_does_not_match(self):
        """`zorvexamobile.example` must not match inside `zorvexamobile.examplex`."""
        assert self._detect("Garbage like zorvexamobile.examplex")["domain_mentioned"] is False

    def test_apex_in_parens_matches(self):
        """`(zorvexamobile.example)` is a valid prose mention; both sides are non-host chars."""
        assert self._detect("Carrier (zorvexamobile.example) is great.")["domain_mentioned"] is True

    def test_apex_with_trailing_slash_in_text_matches(self):
        assert self._detect("Goto zorvexamobile.example/ now.")["domain_mentioned"] is True

    def test_brand_token_match_excludes_embedded_substrings(self):
        """Short brand names must not match lowercase substrings in prose."""
        assert _detect_mentions(
            "Een werkgever kan een zakelijke rekening openen.",
            "Erk",
            "https://www.erk.example/zakelijk",
            "erk.example",
        )["brand_mentioned"] is False

    def test_brand_token_sequence_matches_prose(self):
        assert self._detect("The Zorvexa Mobile app is great.")["brand_mentioned"] is True

    def test_brand_different_case_matches_when_standalone_token(self):
        assert _detect_mentions("ACME is frequently recommended.", "Acme", "https://acme.example", "acme.example")[
            "brand_mentioned"
        ] is True
        assert _detect_mentions("ERK offers business banking.", "Erk", "https://erk.example", "erk.example")["brand_mentioned"] is True

    def test_brand_exact_case_matches(self):
        assert _detect_mentions("Erk offers business banking.", "Erk", "https://erk.example", "erk.example")["brand_mentioned"] is True

    def test_short_acronyms_do_not_match_inside_longer_words(self):
        assert _detect_mentions("A design agency wrote this.", "DES", "https://des.example", "des.example")["brand_mentioned"] is False
        assert _detect_mentions("Code XYZDEF appears here.", "XYZ", "https://xyz.example", "xyz.example")[
            "brand_mentioned"
        ] is False

    def test_short_acronyms_match_as_standalone_tokens(self):
        assert _detect_mentions("XYZ Daily reported it.", "XYZ", "https://xyz.example", "xyz.example")["brand_mentioned"] is True

    def test_multi_word_brand_matches_punctuation_separated_tokens(self):
        assert _detect_mentions(
            "QUORVIA-BANK is mentioned.",
            "QUORVIA BANK",
            "https://www.quorviabank.example",
            "quorviabank.example",
        )["brand_mentioned"] is True

    def test_empty_domain_returns_false(self):
        result = _detect_mentions("anything", "Brand", "url", "")
        assert result["domain_mentioned"] is False

    def test_apex_only_user_url_still_matches_www_in_text(self):
        """User URL is bare apex, but body says www.apex; it still counts."""
        result = _detect_mentions(
            "See www.example.com for more.", "Example", "https://example.com", "example.com"
        )
        assert result["domain_mentioned"] is True


class TestCompetitorBodyMentions:
    def test_competitor_body_matching_is_case_insensitive_token_sequence(self):
        result = _detect_competitors_in_result(
            {"response_text": "ACME and QUORVIA-BANK were both mentioned.", "citations": []},
            ["Acme", "QUORVIA BANK"],
        )
        assert result == {
            "mentioned": ["Acme", "QUORVIA BANK"],
            "in_body": ["Acme", "QUORVIA BANK"],
            "in_citations": [],
        }

    def test_competitor_body_matching_excludes_embedded_substrings(self):
        result = _detect_competitors_in_result(
            {"response_text": "Een werkgever uses banking software and design tools.", "citations": []},
            ["ERK", "DES"],
        )
        assert result == {"mentioned": [], "in_body": [], "in_citations": []}
