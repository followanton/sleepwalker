import sys
from types import ModuleType, SimpleNamespace

import pytest

from sleepwalker import ac_query
from sleepwalker.ca_utils import (
    COUNTRY_NAMES,
    LANGUAGE_NAMES,
    build_i18n_language_only_prompt,
    build_i18n_system_prompt,
    build_i18n_system_prompt_ci,
)


EXPECTED_VISIBILITY_PROMPT = (
    "You are assisting a user in Estonia. Respond in Estonian. "
    "Prioritize sources and context relevant to the Estonia market."
)


def test_estonian_locale_names_and_prompt_contract():
    assert LANGUAGE_NAMES["et"] == "Estonian"
    assert COUNTRY_NAMES["EE"] == "Estonia"
    assert build_i18n_system_prompt("et", "EE") == EXPECTED_VISIBILITY_PROMPT

    content_prompt = build_i18n_system_prompt_ci("et", "EE")
    assert "MARKET CONTEXT: Your analysis must focus on the Estonia market." in content_prompt
    assert "OUTPUT LANGUAGE: Write your response in Estonian." in content_prompt
    assert "The market remains Estonia regardless of the output language." in content_prompt

    language_prompt = build_i18n_language_only_prompt("et")
    assert "You MUST respond in Estonian." in language_prompt
    assert "must be written in Estonian" in language_prompt


class _PerplexityClient:
    def __init__(self):
        self.request = None

    def post(self, path, *, body, cast_to):
        self.request = body
        return {
            "status": "completed",
            "model": "perplexity/sonar",
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "No mention."}]},
            ],
            "usage": {"total_tokens": 1},
        }


class _ResponsesClient:
    def __init__(self):
        self.request = None
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(
            output_text="No mention.",
            output=[],
            usage=SimpleNamespace(total_tokens=1),
        )


@pytest.mark.parametrize(
    ("analyse", "client_factory"),
    [
        (ac_query._analyse_single_prompt_perplexity, _PerplexityClient),
        (ac_query._analyse_single_prompt_openai, _ResponsesClient),
        (ac_query._analyse_single_prompt_grok, _ResponsesClient),
    ],
)
def test_visibility_providers_receive_estonian_system_prompt(analyse, client_factory):
    client = client_factory()

    result = analyse(
        client,
        "test-model",
        "Which tools are available?",
        "Example",
        "https://example.ee",
        "example.ee",
        "et",
        "EE",
    )

    assert result["error"] is None
    if isinstance(client, _PerplexityClient):
        # The Agent API takes the system prompt as top-level instructions.
        assert client.request["instructions"] == EXPECTED_VISIBILITY_PROMPT
    else:
        assert client.request["input"][0] == {
            "role": "system",
            "content": EXPECTED_VISIBILITY_PROMPT,
        }


def test_gemini_receives_estonian_system_instruction(monkeypatch):
    request = {}

    class GenerateContentConfig:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    genai_types = SimpleNamespace(
        GoogleSearch=lambda: object(),
        Tool=lambda **kwargs: kwargs,
        GenerateContentConfig=GenerateContentConfig,
    )
    google_module = ModuleType("google")
    genai_module = ModuleType("google.genai")
    genai_module.types = genai_types
    google_module.genai = genai_module
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)

    def generate_content(**kwargs):
        request.update(kwargs)
        return SimpleNamespace(
            text="No mention.",
            candidates=[],
            usage_metadata=SimpleNamespace(total_token_count=1),
        )

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

    result = ac_query._analyse_single_prompt_gemini(
        client,
        "test-model",
        "Which tools are available?",
        "Example",
        "https://example.ee",
        "example.ee",
        "et",
        "EE",
    )

    assert result["error"] is None
    assert request["config"].system_instruction == EXPECTED_VISIBILITY_PROMPT
