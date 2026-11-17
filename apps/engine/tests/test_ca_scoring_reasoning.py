from sleepwalker.ca_scoring import (
    _band_for_optional_score,
    _sanitize_short_label_fields,
    _sanitize_score_leaks_in_text,
    _sanitize_user_facing_score_text,
)


def test_sanitize_score_leaks_in_reasoning_examples():
    text = (
        "It is strong but not exceptional because it lacks richer evidence "
        "that would push it into the 90s. It also stops short of broader "
        "context that would justify an 85+ score."
    )

    cleaned = _sanitize_score_leaks_in_text(text)

    assert "90s" not in cleaned
    assert "85+" not in cleaned
    assert "move it into a stronger band" in cleaned
    assert "would justify a stronger rating" in cleaned


def test_sanitize_preserves_internal_numeric_score_fields():
    parsed = {
        "sufficiency": {
            "score": 82,
            "reasoning": "Solid depth, but not enough original reporting to merit 90.",
        },
        "freshness": {
            "score": 60,
            "reasoning": "The lack of date signals caps at 60 despite evergreen quality.",
        },
        "trend_scores": [
            {
                "relevance": 75,
                "coverage": 20,
                "gap": "Coverage is too thin for a 70/100 score.",
                "recommendation": "Add examples to justify an 85+ rating.",
            }
        ],
        "top_recommendations": ["Add data so the page scores above 80."],
    }

    cleaned = _sanitize_user_facing_score_text(parsed)

    assert cleaned["sufficiency"]["score"] == 82
    assert cleaned["freshness"]["score"] == 60
    all_text = " ".join(
        [
            cleaned["sufficiency"]["reasoning"],
            cleaned["freshness"]["reasoning"],
            cleaned["trend_scores"][0]["gap"],
            cleaned["trend_scores"][0]["recommendation"],
            cleaned["top_recommendations"][0],
        ]
    )
    assert "90" not in all_text
    assert "60" not in cleaned["freshness"]["reasoning"]
    assert "70/100" not in all_text
    assert "85+" not in all_text
    assert "80" not in all_text


def test_previous_score_context_uses_band_labels():
    assert _band_for_optional_score(86) == "Strong"
    assert _band_for_optional_score(70) == "Good"
    assert _band_for_optional_score(None) == "Unknown"


def test_sanitize_short_label_fields_limits_ai_labels():
    parsed = {
        "trend_scores": [
            {
                "topic_label": "  Immersive Immersive Device Experiences For Buyers  ",
                "recommendation_label": "Add Add Trade-in FAQ Coverage Now",
            },
            {"topic_label": ""},
        ],
        "top_recommendation_labels": ["Improve Pricing Page Details Today", "", 42],
    }

    cleaned = _sanitize_short_label_fields(parsed)

    assert cleaned["trend_scores"][0]["topic_label"] == "Immersive Device Experiences For Buyers"
    assert cleaned["trend_scores"][0]["recommendation_label"] == "Add Trade-in FAQ Coverage Now"
    assert "topic_label" not in cleaned["trend_scores"][1]
    assert cleaned["top_recommendation_labels"] == ["Improve Pricing Page Details Today", "", ""]

    bounded = _sanitize_short_label_fields({"trend_scores": [{
        "topic_label": "one two three four five six seven eight nine",
        "recommendation_label": "x" * 97,
    }], "top_recommendation_labels": ["a", "b", "c", "d"]})
    assert bounded["trend_scores"][0]["topic_label"] == "one two three four five six seven eight"
    assert bounded["trend_scores"][0]["recommendation_label"] == "x" * 96
    assert bounded["top_recommendation_labels"] == ["a", "b", "c"]


def test_sanitize_short_label_fields_falls_back_to_topic_label_for_recommendations():
    parsed = {
        "trend_scores": [
            {
                "topic_label": "Trade-in Messaging",
                "recommendation_label": "",
                "recommendation": "Add clearer trade-in details to the page.",
            }
        ]
    }

    cleaned = _sanitize_short_label_fields(parsed)

    assert cleaned["trend_scores"][0]["recommendation_label"] == "Address Trade-in Messaging"


def test_sanitize_short_label_fields_allows_more_descriptive_labels():
    parsed = {
        "trend_scores": [
            {
                "topic_label": "Trade-in Offers For Premium Device Buyers",
                "recommendation_label": "Strengthen Trade-in Messaging Across Product Pages",
            }
        ],
        "top_recommendation_labels": ["Add Concise Comparison Tables For Buyers"],
    }

    cleaned = _sanitize_short_label_fields(parsed)

    assert cleaned["trend_scores"][0]["topic_label"] == "Trade-in Offers For Premium Device Buyers"
    assert cleaned["trend_scores"][0]["recommendation_label"] == "Strengthen Trade-in Messaging Across Product Pages"
    assert cleaned["top_recommendation_labels"] == ["Add Concise Comparison Tables For Buyers"]
