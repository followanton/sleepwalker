"""A setting that is present but empty counts as not set."""

import pytest

from sleepwalker import (
    ac_prompts,
    ac_query,
    ca_prompt_satisfaction,
    ca_recommendations,
    ca_scoring,
    ca_trends,
    core,
    search_trace,
)

SECONDS = [
    ("AC_PROMPT_TIMEOUT_SECONDS", ac_prompts._get_timeout),
    ("AC_TIMEOUT_SECONDS", ac_query._get_timeout),
    ("PERPLEXITY_TIMEOUT_SECONDS", ca_prompt_satisfaction._get_timeout),
    ("PERPLEXITY_TIMEOUT_SECONDS", ca_trends._get_timeout),
    ("OPENAI_SCORING_TIMEOUT_SECONDS", ca_recommendations._get_timeout),
    ("OPENAI_SCORING_TIMEOUT_SECONDS", ca_scoring._get_scoring_timeout),
]
MODELS = [
    ("AC_PROMPT_MODEL", ac_prompts._get_model),
    ("PERPLEXITY_MODEL", ac_query._get_perplexity_model),
    ("OPENAI_WEB_SEARCH_MODEL", ac_query._get_openai_model),
    ("XAI_GROK_MODEL", ac_query._get_grok_model),
    ("GEMINI_MODEL", ac_query._get_gemini_model),
    ("PERPLEXITY_MODEL", ca_prompt_satisfaction._get_model),
    ("PERPLEXITY_MODEL", ca_trends._get_model),
    ("OPENAI_SCORING_MODEL", ca_recommendations._get_model),
    ("OPENAI_SCORING_MODEL", ca_scoring._get_scoring_model),
]


@pytest.mark.parametrize(
    ("name", "read", "value", "expected"),
    [
        *[(name, read, "7", 7) for name, read in SECONDS],
        *[(name, read, "other-model", "other-model") for name, read in MODELS],
        ("GEMINI_TIMEOUT_MS", ac_query._get_gemini_timeout_ms, "7000", 7000),
        ("GEMINI_MAX_WORKERS", ac_query._get_gemini_max_workers, "1", 1),
        ("GEMINI_SEARCH_TRACE", search_trace.gemini_search_trace_enabled, "true", True),
        ("SLEEPWALKER_REFERER", core.default_referer, "https://a.example/", "https://a.example/"),
    ],
)
def test_empty_setting_counts_as_not_set(name, read, value, expected, monkeypatch):
    monkeypatch.delenv(name, raising=False)
    default = read()
    assert default != expected
    for empty in ("", "  "):
        monkeypatch.setenv(name, empty)
        assert read() == default
    monkeypatch.setenv(name, f" {value} ")
    assert read() == expected


@pytest.mark.parametrize(("name", "read"), SECONDS)
def test_error_about_a_number_names_the_setting(name, read, monkeypatch):
    monkeypatch.setenv(name, "soon")
    with pytest.raises(RuntimeError, match=f"^{name} must be an integer$"):
        read()
