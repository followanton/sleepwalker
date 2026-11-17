"""
Tests for the Perplexity Agent API client and answered-model tracking.

Covers sleepwalker/perplexity_agent.py (request body, response parsing,
legacy id translation), the Perplexity visibility probe and trend discovery
built on it, the answered-model metadata every visibility platform records,
and the parameters AI citation prompt generation sends to reasoning models.
No external calls: clients are in-memory fakes.
"""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sleepwalker import ac_prompts, ac_query, ca_trends, perplexity_agent
from sleepwalker.ca_utils import _is_retryable


def _agent_payload(*, text="Acme and Zorvexa lead [1].", results=None, status="completed", model="perplexity/sonar"):
    output = []
    if results is not None:
        output.append({"type": "search_results", "queries": ["best headphones"], "results": results})
    output.append({"type": "message", "content": [{"type": "output_text", "text": text}]})
    return {
        "status": status,
        "model": model,
        "output": output,
        "usage": {
            "input_tokens": 400,
            "output_tokens": 60,
            "total_tokens": 460,
            "cost": {"total_cost": 0.0045, "tool_calls_cost": 0.0025},
        },
    }


class _FakeAgentClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def post(self, path, *, body, cast_to):
        self.calls.append({"path": path, "body": body, "cast_to": cast_to})
        return self.payload


class TestAgentModelId:
    @pytest.mark.parametrize("legacy", ["sonar", "sonar-pro", "sonar-reasoning-pro", "", None, "  sonar "])
    def test_legacy_sonar_ids_map_to_perplexity_sonar(self, legacy):
        assert perplexity_agent.agent_model_id(legacy) == "perplexity/sonar"

    @pytest.mark.parametrize("agent_id", ["perplexity/sonar", "openai/gpt-6-luna"])
    def test_agent_ids_pass_through(self, agent_id):
        assert perplexity_agent.agent_model_id(agent_id) == agent_id


class TestCreateResponse:
    def test_web_search_request_body(self):
        client = _FakeAgentClient(_agent_payload(results=[]))
        perplexity_agent.create_response(
            client,
            model="sonar",
            prompt="Which headphones are best?",
            instructions="Answer in Estonian.",
            max_output_tokens=1500,
            temperature=0.1,
        )
        call = client.calls[0]
        assert call["path"] == "/agent"
        assert call["cast_to"] is object
        assert call["body"] == {
            "model": "perplexity/sonar",
            "input": [{"type": "message", "role": "user", "content": "Which headphones are best?"}],
            "instructions": "Answer in Estonian.",
            "tools": [{"type": "web_search"}],
            "tool_choice": "required",
            "max_output_tokens": 1500,
            "temperature": 0.1,
        }

    def test_without_web_search_or_instructions(self):
        client = _FakeAgentClient(_agent_payload())
        perplexity_agent.create_response(client, model="sonar", prompt="Analyse.", web_search=False)
        body = client.calls[0]["body"]
        assert "tools" not in body
        assert "tool_choice" not in body
        assert "instructions" not in body

    @pytest.mark.parametrize("status", ["failed", "cancelled"])
    def test_failed_response_raises_non_retryable_error(self, status):
        payload = _agent_payload(status=status)
        payload["error"] = {"message": "invalid input", "code": "invalid_request"}
        client = _FakeAgentClient(payload)
        with pytest.raises(perplexity_agent.PerplexityAgentError, match="invalid input") as excinfo:
            perplexity_agent.create_response(client, model="sonar", prompt="q")
        assert _is_retryable(excinfo.value) is False

    @pytest.mark.parametrize("code", ["server_error", "rate_limit_exceeded", "model_overloaded", "timeout"])
    def test_transient_failure_is_retryable(self, code):
        payload = _agent_payload(status="failed")
        payload["error"] = {"message": "try again", "code": code}
        with pytest.raises(perplexity_agent.PerplexityAgentError) as excinfo:
            perplexity_agent.create_response(_FakeAgentClient(payload), model="sonar", prompt="q")
        assert excinfo.value.status_code == 503
        assert _is_retryable(excinfo.value) is True

    def test_cancelled_is_final_even_with_transient_code(self):
        payload = _agent_payload(status="cancelled")
        payload["error"] = {"message": "stopped", "code": "server_error"}
        with pytest.raises(perplexity_agent.PerplexityAgentError) as excinfo:
            perplexity_agent.create_response(_FakeAgentClient(payload), model="sonar", prompt="q")
        assert _is_retryable(excinfo.value) is False

    @pytest.mark.parametrize("status", ["queued", "in_progress", "something_new"])
    def test_unusable_status_raises_with_its_name(self, status):
        with pytest.raises(perplexity_agent.PerplexityAgentError, match=status):
            perplexity_agent.create_response(_FakeAgentClient(_agent_payload(status=status)), model="sonar", prompt="q")

    def test_missing_status_is_accepted(self):
        payload = _agent_payload()
        del payload["status"]
        response = perplexity_agent.create_response(_FakeAgentClient(payload), model="sonar", prompt="q")
        assert perplexity_agent.response_text(response) == "Acme and Zorvexa lead [1]."

    def test_incomplete_response_keeps_partial_text(self):
        client = _FakeAgentClient(_agent_payload(status="incomplete", text="Partial answer"))
        response = perplexity_agent.create_response(client, model="sonar", prompt="q")
        assert perplexity_agent.response_text(response) == "Partial answer"

    def test_non_dict_payload_raises(self):
        with pytest.raises(perplexity_agent.PerplexityAgentError):
            perplexity_agent.create_response(_FakeAgentClient("oops"), model="sonar", prompt="q")


class TestResponseParsing:
    def test_text_urls_queries_and_usage(self):
        response = {
            "output": [
                {"type": "search_results", "queries": ["q1"], "results": [
                    {"id": 1, "url": "https://a.example/one"},
                    {"id": 2, "url": "  "},
                    {"id": 3},
                ]},
                {"type": "message", "content": [
                    {"type": "output_text", "text": "First part. "},
                    {"type": "reasoning", "text": "ignored"},
                    {"type": "output_text", "text": "Second part [1]."},
                ]},
                {"type": "search_results", "queries": ["q2"], "results": [
                    {"id": 4, "url": "https://b.example/two"},
                ]},
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "cost": {"total_cost": 0.004}},
        }
        assert perplexity_agent.response_text(response) == "First part. Second part [1]."
        assert perplexity_agent.search_result_urls(response) == [
            "https://a.example/one", "https://b.example/two",
        ]
        assert perplexity_agent.search_queries(response) == ["q1", "q2"]
        assert perplexity_agent.total_tokens(response) == 15
        assert perplexity_agent.usage_metadata(response) == {
            "input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "cost_usd": 0.004,
        }

    def test_empty_response_is_safe(self):
        assert perplexity_agent.response_text({}) == ""
        assert perplexity_agent.search_result_urls({}) == []
        assert perplexity_agent.total_tokens({"usage": "bad"}) == 0
        assert perplexity_agent.usage_metadata({}) == {}

    def test_urls_repeated_across_searches_are_listed_once(self):
        response = {"output": [
            {"type": "search_results", "results": [{"url": "https://a.example"}, {"url": "https://b.example"}]},
            {"type": "search_results", "results": [{"url": "https://b.example"}, {"url": "https://c.example"}]},
        ]}
        assert perplexity_agent.search_result_urls(response) == [
            "https://a.example", "https://b.example", "https://c.example",
        ]

    def test_plain_string_message_content(self):
        response = {"output": [{"type": "message", "content": "Plain answer."}]}
        assert perplexity_agent.response_text(response) == "Plain answer."


class TestPerplexityVisibilityProbe:
    def test_citations_come_from_search_results(self):
        client = _FakeAgentClient(_agent_payload(results=[
            {"id": 1, "url": "https://www.acme-audio.example/headphones"},
            {"id": 2, "url": "https://www.headphone-lab.example/headphones"},
        ]))
        result = ac_query._analyse_single_prompt_perplexity(
            client, "sonar", "Which headphones are best?", "Acme", "https://www.acme-audio.example/headphones",
            "acme-audio.example",
        )
        assert result["error"] is None
        assert result["citations"] == [
            "https://www.acme-audio.example/headphones", "https://www.headphone-lab.example/headphones",
        ]
        assert result["citation_mentions"]["url_mentioned"] is True
        assert result["tokens_used"] == 460
        metadata = result["provider_metadata"]
        assert metadata["provider"] == "perplexity"
        assert metadata["model"] == "sonar"
        assert metadata["answered_model"] == "perplexity/sonar"
        assert metadata["model_substituted"] is False
        assert metadata["search_result_count"] == 2
        assert metadata["usage"]["cost_usd"] == 0.0045
        assert "instructions" not in client.calls[0]["body"]

    def test_provider_error_becomes_errored_prompt(self):
        client = _FakeAgentClient(_agent_payload(status="failed"))
        result = ac_query._analyse_single_prompt_perplexity(
            client, "sonar", "q", "Acme", "https://www.acme-audio.example", "acme-audio.example",
        )
        assert "failed" in result["error"]
        assert result["citations"] == []


class TestAnsweredModelMetadata:
    def test_gemini_rerouting_is_flagged(self, caplog):
        with caplog.at_level(logging.WARNING, logger="sleepwalker.ac_query"):
            metadata = ac_query._answered_model_metadata("gemini", "gemini-3.7-flash", "gemini-3.8-flash")
        assert metadata == {"answered_model": "gemini-3.8-flash", "model_substituted": True}
        assert "answered with gemini-3.8-flash" in caplog.text

    @pytest.mark.parametrize(
        ("platform", "requested", "answered"),
        [
            ("openai", "gpt-5.4-mini", "gpt-5.4-mini-2026-03-17"),
            ("grok", "grok-4.20-0309-non-reasoning", "grok-4.20-0309-non-reasoning"),
            ("grok", "grok-4.20", "grok-4.20-0309"),
            ("perplexity", "sonar", "perplexity/sonar"),
            ("perplexity", "sonar-pro", "perplexity/sonar"),
            ("grok", "grok-4.7", "grok-4.7"),
        ],
    )
    def test_snapshots_and_prefixes_are_not_substitutions(self, platform, requested, answered):
        metadata = ac_query._answered_model_metadata(platform, requested, answered)
        assert metadata == {"answered_model": answered, "model_substituted": False}

    @pytest.mark.parametrize(
        ("platform", "requested", "answered"),
        [
            ("gemini", "gemini-3.6-flash", "gemini-3.6-flash-lite"),
            ("openai", "gpt-5.4", "gpt-5.4-mini"),
            ("gemini", "gemini-3.5-flash", "gemini-3.6-flash"),
        ],
    )
    def test_variant_downgrades_are_substitutions(self, platform, requested, answered):
        assert ac_query._answered_model_metadata(platform, requested, answered)["model_substituted"] is True

    @pytest.mark.parametrize("answered", [None, "", "  ", MagicMock()])
    def test_missing_answer_model_records_nothing(self, answered):
        assert ac_query._answered_model_metadata("openai", "gpt-6-luna", answered) == {}

    def test_responses_api_metadata_counts_search_calls(self):
        response = SimpleNamespace(
            model="gpt-6-luna",
            output=[SimpleNamespace(type="web_search_call"), SimpleNamespace(type="web_search_call"),
                    SimpleNamespace(type="message")],
            usage=SimpleNamespace(
                input_tokens=12000, output_tokens=300, total_tokens=12300,
                output_tokens_details=SimpleNamespace(reasoning_tokens=120),
            ),
        )
        assert ac_query._responses_api_metadata("openai", "openai", "gpt-6-luna", response) == {
            "provider": "openai",
            "model": "gpt-6-luna",
            "usage": {"input_tokens": 12000, "output_tokens": 300, "total_tokens": 12300, "reasoning_tokens": 120},
            "web_search_call_count": 2,
            "answered_model": "gpt-6-luna",
            "model_substituted": False,
        }


class TestTrendDiscovery:
    @patch("openai.OpenAI")
    def test_uses_agent_web_search_and_search_result_citations(self, mock_openai, monkeypatch):
        monkeypatch.setenv("PERPLEXITY_API_KEY", "test-key")
        monkeypatch.delenv("PERPLEXITY_MODEL", raising=False)
        text = (
            '{"industry": "consumer audio", "trends": [{"topic": "Spatial audio [web:1]", '
            '"description": "Growing fast [2].", "relevance": "high", "opportunity": "Cover it."}]}'
        )
        client = _FakeAgentClient(_agent_payload(text=text, results=[
            {"id": 1, "url": "https://www.acme-audio.example/blog/spatial"},
            {"id": 2, "url": "https://www.hifi-reviews.example/trends"},
        ]))
        mock_openai.return_value = client

        result = ca_trends.discover_trends(
            content_view="Acme makes headphones with spatial audio for travellers.",
            url="https://www.acme-audio.example/headphones",
        )

        assert mock_openai.call_args.kwargs["base_url"] == "https://api.perplexity.ai/v1"
        body = client.calls[0]["body"]
        assert body["model"] == "perplexity/sonar"
        assert body["tools"] == [{"type": "web_search"}]
        assert "trends analyst" in body["instructions"]
        assert result["error"] is None
        assert result["trends"][0]["topic"] == "Spatial audio"
        assert result["trends"][0]["description"] == "Growing fast."
        # The page's own domain is filtered out of trend sources.
        assert result["citations"] == ["https://www.hifi-reviews.example/trends"]
        assert result["tokens_used"] == 460


class TestPromptGenerationParameters:
    @patch("openai.OpenAI")
    def test_reasoning_model_compatible_parameters(self, mock_openai, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.delenv("AC_PROMPT_MODEL", raising=False)
        response = MagicMock()
        response.choices = [MagicMock()]
        response.choices[0].message.content = '{"prompts": ["a", "b", "c", "d", "e"]}'
        response.usage.total_tokens = 120
        client = MagicMock()
        client.chat.completions.create.return_value = response
        mock_openai.return_value = client

        result = ac_prompts.generate_prompts(
            content_view="Acme makes noise-cancelling headphones for long flights.",
            brand_name="Acme",
            url="https://www.acme-audio.example/headphones",
        )

        kwargs = client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == "gpt-6-luna"
        assert kwargs["max_completion_tokens"] == ac_prompts.MAX_TOKENS
        # gpt-6-luna rejects both of these with HTTP 400.
        assert "max_tokens" not in kwargs
        assert "temperature" not in kwargs
        assert result["error"] is None
        assert len(result["prompts"]) == 5
