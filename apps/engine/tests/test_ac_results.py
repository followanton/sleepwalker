"""Every answer of an AI Visibility query has the same fields, whatever the test asks for.

Nothing here uses the network: the HTTP transport below the SDKs is replaced.
"""

import httpx
import pytest

from sleepwalker.ac_query import query_citations

MODELS = {
    "perplexity": "sonar",
    "openai": "model-of-openai",
    "grok": "model-of-grok",
    "gemini": "model-of-gemini",
}
ALL = ",".join(MODELS)


def _answer(request: httpx.Request) -> httpx.Response:
    """A Perplexity answer to the first prompt, an error for everything else."""
    if request.url.host == "api.perplexity.ai" and b"First question" in request.content:
        text = "Try Acme or Rival."
        message = {"type": "message", "content": [{"type": "output_text", "text": text}]}
        return httpx.Response(200, json={"status": "completed", "output": [message]})
    return httpx.Response(400, json={"error": {"message": "refused", "code": 400}})


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    for name in ("PERPLEXITY_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "made-up")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: _answer(request))


def _query(platform, competitors=None):
    return query_citations(
        ["First question", "Second question"],
        "Acme",
        "https://www.acme.example/",
        platform=platform,
        competitors=competitors,
        models=MODELS,
    )


def test_every_answer_names_its_platform_and_model():
    results = _query(ALL)["results"]

    assert [(r["platform"], r["model"]) for r in results] == [
        (platform, model) for platform, model in MODELS.items() for _ in range(2)
    ]
    assert [r["prompt"] for r in results] == ["First question", "Second question"] * 4
    # Only the first one is an answer, the others are errors.
    assert [bool(r["error"]) for r in results] == [False] + [True] * 7
    assert results[0]["mentioned"] is True


def test_answers_of_a_single_platform_name_the_model_too():
    result = _query("grok")
    assert {r["model"] for r in result["results"]} == {result["model"]} == {"model-of-grok"}


@pytest.mark.parametrize("platform", ["perplexity", "grok", ALL])
@pytest.mark.parametrize("competitors", [None, [], [" "]])
def test_mentions_are_empty_without_competitors(platform, competitors):
    result = _query(platform, competitors)
    assert [r["competitor_mentions"] for r in result["results"]] == [{}] * len(result["results"])
    assert "competitors" not in result


@pytest.mark.parametrize("platform", ["perplexity", ALL])
def test_mentions_of_competitors(platform):
    result = _query(platform, ["Rival", "Someone else"])
    found = {"mentioned": ["Rival"], "in_body": ["Rival"], "in_citations": []}
    nothing = {"mentioned": [], "in_body": [], "in_citations": []}
    first, *errors = [r["competitor_mentions"] for r in result["results"]]
    assert first == found
    assert errors == [nothing] * len(errors)
    assert result["summary"]["competitor_stats"]["Rival"]["total_mentions"] == 1


def test_a_platform_without_a_key_does_not_spoil_the_others(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")

    both = _query("openai,perplexity")
    assert both["error"] is None
    assert [(r["platform"], r["model"], r["error"]) for r in both["results"][:2]] == [
        ("openai", "model-of-openai", "Missing OPENAI_API_KEY")
    ] * 2
    # The questions to the other platform are answered (the first) and refused (the second) as usual.
    assert (both["summary"]["total_prompts"], both["summary"]["errored_count"], both["summary"]["mention_rate"]) == (1, 3, 100)
    assert both["platform_results"]["openai"]["error"] == "Missing OPENAI_API_KEY"

    monkeypatch.delenv("PERPLEXITY_API_KEY")
    none = _query("openai,perplexity")
    assert (none["results"], none["error"]) == ([], "openai: Missing OPENAI_API_KEY; perplexity: Missing PERPLEXITY_API_KEY")
    assert _query("openai")["error"] == "Missing OPENAI_API_KEY"


def test_platform_blocks_repeat_the_same_answers():
    result = _query(ALL, ["Rival"])
    repeated = [r for block in result["platform_results"].values() for r in block["results"]]
    assert repeated == [
        {key: value for key, value in r.items() if key != "search_trace"} for r in result["results"]
    ]
