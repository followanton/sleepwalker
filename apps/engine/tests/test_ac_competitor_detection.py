"""
Unit tests for competitor detection in ac_query.py

Tests the _is_whole_word_match and _detect_competitors_in_result functions
to ensure proper word boundary matching and avoid false positives.
"""

import pytest
from sleepwalker.ac_query import _is_whole_word_match, _detect_competitors_in_result


class TestIsWholeWordMatch:
    """Tests for the _is_whole_word_match helper function."""

    def test_exact_match(self):
        """Should match when word appears exactly."""
        assert _is_whole_word_match("I love Acme shoes", "Acme") is True

    def test_case_insensitive(self):
        """Should match regardless of case."""
        assert _is_whole_word_match("I love ACME shoes", "acme") is True
        assert _is_whole_word_match("I love acme shoes", "ACME") is True

    def test_word_at_start(self):
        """Should match word at the start of text."""
        assert _is_whole_word_match("Acme makes great shoes", "Acme") is True

    def test_word_at_end(self):
        """Should match word at the end of text."""
        assert _is_whole_word_match("I prefer Acme", "Acme") is True

    def test_word_with_punctuation(self):
        """Should match word followed or preceded by punctuation."""
        assert _is_whole_word_match("Acme, Quillon, and Brimtrek", "Acme") is True
        assert _is_whole_word_match("Check out Acme.", "Acme") is True
        assert _is_whole_word_match("(Acme)", "Acme") is True

    # Edge cases - should not match
    def test_no_match_substring_in_larger_word(self):
        """Should not match when word is part of a larger word."""
        assert _is_whole_word_match("I use Google daily", "Go") is False
        assert _is_whole_word_match("I use Google daily", "Goo") is False
        assert _is_whole_word_match("I use Google daily", "ogle") is False

    def test_no_match_ai_in_fair(self):
        """Should not match 'AI' inside 'FAIR'."""
        assert _is_whole_word_match("FAIR is a research lab", "AI") is False

    def test_no_match_ms_in_terms(self):
        """Should not match 'MS' inside 'TERMS'."""
        assert _is_whole_word_match("See our TERMS of service", "MS") is False

    def test_no_match_when_not_present(self):
        """Should not match when word is not in text."""
        assert _is_whole_word_match("I love running", "Acme") is False

    def test_empty_inputs(self):
        """Should handle empty inputs gracefully."""
        assert _is_whole_word_match("", "Acme") is False
        assert _is_whole_word_match("Some text", "") is False

    def test_punctuation_in_competitor_token_sequences(self):
        assert _is_whole_word_match("Check out Zorvexa.com today", "Zorvexa.com") is True
        assert _is_whole_word_match("Try the Q&Z service", "Q&Z") is True


class TestDetectCompetitorsInResult:
    """Tests for the _detect_competitors_in_result function."""

    def test_no_competitors(self):
        """Should return empty lists when no competitors provided."""
        result = {"response_text": "Some text", "citations": []}
        output = _detect_competitors_in_result(result, [])
        assert output == {"mentioned": [], "in_body": [], "in_citations": []}

    def test_competitor_in_body(self):
        """Should detect competitor in response text."""
        result = {
            "response_text": "Acme makes great running shoes.",
            "citations": []
        }
        output = _detect_competitors_in_result(result, ["Acme", "Quillon"])
        assert "Acme" in output["mentioned"]
        assert "Acme" in output["in_body"]
        assert "Acme" not in output["in_citations"]
        assert "Quillon" not in output["mentioned"]

    def test_competitor_in_citations(self):
        """Should detect competitor in citation URLs."""
        result = {
            "response_text": "Check out these running shoes.",
            "citations": ["https://www.acme.example/running", "https://example.com"]
        }
        output = _detect_competitors_in_result(result, ["Acme", "Quillon"])
        assert "Acme" in output["mentioned"]
        assert "Acme" in output["in_citations"]
        assert "Acme" not in output["in_body"]

    def test_competitor_in_both(self):
        """Should detect competitor in both body and citations."""
        result = {
            "response_text": "Acme makes great running shoes.",
            "citations": ["https://www.acme.example/running"]
        }
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output["mentioned"] == ["Acme"]
        assert output["in_body"] == ["Acme"]
        assert output["in_citations"] == ["Acme"]

    def test_no_false_positive_go_google(self):
        """Should not match 'Go' when only 'Google' is present."""
        result = {
            "response_text": "Google is a search engine.",
            "citations": ["https://www.google.com"]
        }
        output = _detect_competitors_in_result(result, ["Go"])
        assert output["mentioned"] == []
        assert output["in_body"] == []
        assert output["in_citations"] == []

    def test_multiple_competitors(self):
        """Should detect multiple competitors correctly."""
        result = {
            "response_text": "Acme and Quillon are popular brands.",
            "citations": ["https://brimtrek.example"]
        }
        output = _detect_competitors_in_result(result, ["Acme", "Quillon", "Brimtrek"])
        assert set(output["mentioned"]) == {"Acme", "Quillon", "Brimtrek"}
        assert set(output["in_body"]) == {"Acme", "Quillon"}
        assert output["in_citations"] == ["Brimtrek"]

    def test_handles_none_values(self):
        """Should handle None values in result dict."""
        result = {"response_text": None, "citations": None}
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output == {"mentioned": [], "in_body": [], "in_citations": []}


class TestCompetitorInlineCitationStripping:
    """Verifies that inline citation patterns like `(acme.example)` or `[label](url)`
    are stripped from body text before competitor detection, to avoid
    double-counting a source attribution as an organic in-body mention."""

    def test_competitor_only_in_paren_citation_not_flagged_in_body(self):
        """`(acme.example)` in body is a citation marker, not an organic mention."""
        result = {
            "response_text": "Quillon Glide 14 is a great running shoe. (acme.example)",
            "citations": ["https://www.acme.example/shoes"],
        }
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output["in_body"] == []
        assert output["in_citations"] == ["Acme"]
        assert output["mentioned"] == ["Acme"]

    def test_competitor_in_markdown_link_not_flagged_in_body(self):
        """Markdown inline link `[Acme](url)` is stripped before body check."""
        result = {
            "response_text": "Great shoe [Acme](https://acme.example) source.",
            "citations": ["https://acme.example"],
        }
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output["in_body"] == []
        assert output["in_citations"] == ["Acme"]

    def test_prose_competitor_mention_still_detected(self):
        """Competitor mentioned in prose (not citation) must still be flagged."""
        result = {
            "response_text": "Acme makes the best running shoes (shoereviews.example).",
            "citations": ["https://shoereviews.example"],
        }
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output["in_body"] == ["Acme"]

    def test_competitor_in_prose_and_as_citation(self):
        """Prose mention + citation marker on same competitor: in_body still true."""
        result = {
            "response_text": "Acme is popular. (acme.example)",
            "citations": ["https://acme.example"],
        }
        output = _detect_competitors_in_result(result, ["Acme"])
        assert output["in_body"] == ["Acme"]
        assert output["in_citations"] == ["Acme"]
