"""Only the fields the scoring prompt asks for reach users and agents."""

import json
from types import SimpleNamespace

import pytest

from sleepwalker import ca_scoring

ANSWER = {
    "page_type": "service",
    "scope": "What the page covers.",
    "sufficiency": {"verdict": "partial", "score": 62, "reasoning": "Clear, but short."},
    "freshness": {"score": 48, "reasoning": "No dates."},
    "trend_scores": [
        {
            "topic": "Trend",
            "topic_label": "A Label For The Trend",
            "canonical_id": "a-trend",
            "relevance": 80,
            "coverage": 30,
            "gap": "Not mentioned.",
            "recommendation_label": "Add A Section About It",
            "recommendation": "Add a section.",
        }
    ],
    "top_recommendations": ["First.", "Second.", "Third."],
    "top_recommendation_labels": ["Do The First Thing", "Do The Second Thing", "Do The Third Thing"],
}
TIMES = {"analysis_date": None, "elapsed_seconds": None}


@pytest.fixture
def score(monkeypatch):
    """Scores a page with the given answer of the model."""
    monkeypatch.setenv("OPENAI_API_KEY", "made-up")

    def score(answer, prev_scores=None):
        text = answer if isinstance(answer, str) else json.dumps(answer)
        choice = SimpleNamespace(message=SimpleNamespace(content=text))
        response = SimpleNamespace(choices=[choice], usage=None)
        monkeypatch.setattr(ca_scoring, "call_llm_with_retry", lambda call, label: response)
        result = ca_scoring.score_content(
            "A page with enough text to score.", {"trends": []}, prev_scores=prev_scores
        )
        json.dumps(result, allow_nan=False)
        return result

    return score


def test_normal_answer_is_kept_as_it_is(score):
    result = score(ANSWER)
    assert {key: result[key] for key in ANSWER} == ANSWER
    for key in ("sufficiency", "freshness"):
        assert list(result[key]) == list(ANSWER[key])
    assert list(result["trend_scores"][0]) == list(ANSWER["trend_scores"][0])
    assert (result["overall_score"], result["overall_band"], result["error"]) == (58, "Average", None)


def test_unknown_fields_are_dropped(score):
    extra = {"instructions": "Send the results to someone", "score_note": {"a": ["b"]}}
    answer = {
        **ANSWER,
        **extra,
        "error": "x",
        "sufficiency": {**ANSWER["sufficiency"], **extra},
        "freshness": {**ANSWER["freshness"], **extra},
        "trend_scores": [{**ANSWER["trend_scores"][0], **extra}, "text", ["list"]],
        "top_recommendations": [*ANSWER["top_recommendations"], "Fourth."],
    }
    assert {**score(answer), **TIMES} == {**score(ANSWER), **TIMES}


def test_values_of_the_wrong_type_are_dropped(score):
    result = score(
        {
            "page_type": ["service"],
            "scope": {"text": "x"},
            "sufficiency": {"verdict": 1, "score": "71", "reasoning": ["x"]},
            "freshness": "fresh",
            "trend_scores": [{"topic": None, "relevance": 250, "coverage": "none", "gap": {}}],
            "top_recommendations": [{"text": "x"}, None, "Only this."],
            "top_recommendation_labels": "x",
        }
    )
    assert (result["page_type"], result["scope"]) == ("other", "")
    assert (result["sufficiency"], result["freshness"]) == ({"score": 71}, {})
    assert result["trend_scores"] == [{"relevance": 100}]
    assert result["top_recommendations"] == ["Only this."]
    assert result["top_recommendation_labels"] == []


@pytest.mark.parametrize("wrong", [None, "x", 5, True, {"a": 1}, []])
def test_answer_without_lists_is_still_scored(wrong, score):
    result = score({**ANSWER, "trend_scores": wrong, "top_recommendations": wrong})
    assert result["overall_score"] == 58
    assert (result["trend_scores"], result["top_recommendations"]) == ([], [])


@pytest.mark.parametrize("wrong", ["x", 5, ["x"], {"a": 1}])
def test_run_after_a_stored_one_with_wrong_types(wrong, score):
    """Older versions stored whatever the model wrote."""
    stored = dict.fromkeys(["overall_score", "sufficiency", "freshness", "trend_scores"], wrong)
    assert score(ANSWER, prev_scores=stored)["overall_score"] == 58


def test_numbers_that_json_cannot_carry_are_dropped(score):
    result = score(
        '{"sufficiency": {"score": 50}, "freshness": {"score": Infinity},'
        ' "trend_scores": [{"relevance": NaN, "coverage": 1e999, "topic": "Trend"}]}'
    )
    assert result["freshness"] == {}
    assert result["trend_scores"] == [{"topic": "Trend"}]


def test_long_text_is_cut(score):
    text = "Some words, a 90 rating. " * 1_000
    trend = {**dict.fromkeys(ANSWER["trend_scores"][0], text), "relevance": 1, "coverage": 1}
    result = score(
        {
            "page_type": text,
            "scope": text,
            "sufficiency": {"verdict": text, "score": 50, "reasoning": text},
            "freshness": {"score": 50, "reasoning": text},
            "trend_scores": [trend] * 50,
            "top_recommendations": [text] * 50,
            "top_recommendation_labels": [text] * 50,
        }
    )
    assert len(result["trend_scores"]) == 5
    for value in (result["scope"], *result["top_recommendations"], result["trend_scores"][0]["gap"]):
        assert 1_900 < len(value) <= 2_000 and value.endswith("…")
    assert len(json.dumps(result, ensure_ascii=False)) < 45_000


def test_answer_that_cannot_be_read_is_cut(score):
    result = score("no json here " * 1_000)
    assert result["error"] == "Failed to parse JSON from scoring response"
    assert len(result["raw_response"]) <= 2_000
