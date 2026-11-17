"""
Unit tests for sleepwalker.ca_prompt_satisfaction: Perplexity-based prompt analysis.

Tests cover:
  - Input validation (empty content, missing prompts, no API key)
  - Citation stripping
  - Prompt capping at MAX_PROMPTS
  - Response parsing
  - Error handling
"""

import sys
import os
import json
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sleepwalker.ca_prompt_satisfaction import (
    analyze_prompt_satisfaction,
    _strip_citations,
    _build_system_prompt,
    MAX_PROMPTS,
)


# ---------------------------------------------------------------------------
# Unit tests for helper functions
# ---------------------------------------------------------------------------

class TestStripCitations:
    def test_removes_single_citation(self):
        assert _strip_citations("Hello [1] world") == "Hello world"

    def test_removes_multiple_citations(self):
        assert _strip_citations("Test [1][2][3] text") == "Test text"

    def test_handles_punctuation(self):
        assert _strip_citations("Some text [1], here [2].") == "Some text, here."

    def test_normalizes_whitespace(self):
        assert _strip_citations("Multiple  [1]  spaces") == "Multiple spaces"

    def test_no_citations(self):
        assert _strip_citations("Plain text without citations") == "Plain text without citations"


class TestSystemPrompt:
    def test_contains_json_format(self):
        prompt = _build_system_prompt()
        example = json.loads(prompt[prompt.index("{"):])
        assert set(example) == {"prompt_analysis"}
        assert len(example["prompt_analysis"]) == 1
        fields = example["prompt_analysis"][0]
        assert set(fields) == {"prompt", "match_reason", "gap", "action"}
        assert all(isinstance(value, str) and value.strip() for value in fields.values())

    def test_contains_date(self, monkeypatch):
        from datetime import datetime, timezone
        from sleepwalker import ca_prompt_satisfaction as module
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 1, 31, 23, 59, tzinfo=timezone.utc)
        monkeypatch.setattr(module, "datetime", Clock)
        assert "January 2026" in _build_system_prompt()


# ---------------------------------------------------------------------------
# Unit tests for input validation
# ---------------------------------------------------------------------------

class TestInputValidation:
    def test_missing_api_key(self):
        """Returns error when PERPLEXITY_API_KEY is not set."""
        with patch.dict(os.environ, {"PERPLEXITY_API_KEY": ""}):
            result = analyze_prompt_satisfaction(
                content_view="Some content here",
                prompts=["test prompt"],
            )
        assert result["error"] is not None
        assert "PERPLEXITY_API_KEY" in result["error"]
        assert result["prompt_analysis"] == []

    def test_empty_content_view(self):
        """Returns error when content_view is empty or too short."""
        with patch.dict(os.environ, {"PERPLEXITY_API_KEY": "test-key"}):
            result = analyze_prompt_satisfaction(
                content_view="",
                prompts=["test prompt"],
            )
        assert result["error"] is not None
        assert "empty" in result["error"].lower() or "short" in result["error"].lower()

    def test_no_prompts(self):
        """Returns error when prompts list is empty."""
        with patch.dict(os.environ, {"PERPLEXITY_API_KEY": "test-key"}):
            result = analyze_prompt_satisfaction(
                content_view="Valid content that is long enough to process",
                prompts=[],
            )
        assert result["error"] is not None
        assert "prompts" in result["error"].lower()


def _agent_payload(text, total_tokens):
    """Minimal Perplexity Agent API response carrying one message."""
    return {
        "status": "completed",
        "model": "perplexity/sonar",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": text}]},
        ],
        "usage": {"total_tokens": total_tokens},
    }


class TestPromptCapping:
    @patch("openai.OpenAI")
    def test_caps_prompts_at_max(self, mock_openai):
        """Prompts are capped at MAX_PROMPTS."""
        # Create more prompts than MAX_PROMPTS
        prompts = [f"prompt {i}" for i in range(MAX_PROMPTS + 3)]

        mock_client = MagicMock()
        mock_client.post.return_value = _agent_payload('{"prompt_analysis": []}', 100)
        mock_openai.return_value = mock_client

        with patch.dict(os.environ, {"PERPLEXITY_API_KEY": "test-key"}):
            analyze_prompt_satisfaction(
                content_view="Valid content that is long enough to process",
                prompts=prompts,
            )

        # Verify the message sent only contains MAX_PROMPTS prompts
        body = mock_client.post.call_args.kwargs["body"]
        user_message = body["input"][0]["content"]
        # Count prompt occurrences in the message
        assert user_message.count("prompt ") == MAX_PROMPTS
        # The analysis is grounded in the page content, so it skips web search.
        assert "tools" not in body


class TestResponseParsing:
    @patch("openai.OpenAI")
    def test_parses_valid_response(self, mock_openai):
        """Successfully parses a valid JSON response."""
        mock_client = MagicMock()
        mock_client.post.return_value = _agent_payload(
            '''
        {
            "prompt_analysis": [
                {"prompt": "test [1] prompt", "gap": "missing [web:2] info", "action": "add more"}
            ]
        }
        ''',
            150,
        )
        mock_openai.return_value = mock_client
        
        with patch.dict(os.environ, {"PERPLEXITY_API_KEY": "test-key"}):
            result = analyze_prompt_satisfaction(
                content_view="Valid content that is long enough to process",
                prompts=["test prompt"],
            )
        
        assert result["error"] is None
        assert len(result["prompt_analysis"]) == 1
        assert result["prompt_analysis"] == [{
            "prompt": "test prompt", "match_reason": "", "gap": "missing info", "action": "add more",
        }]
        assert result["tokens_used"] == 150
