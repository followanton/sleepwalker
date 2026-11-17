from sleepwalker.ca_recommendations import (
    _fallback_recommendation_items,
    _parse_recommendation_items,
    synthesize_recommendations,
)


def test_parse_recommendation_items_accepts_labeled_objects():
    parsed = {
        "recommendations": [
            {
                "label": "Add Add Comparison Table",
                "recommendation": "Add a comparison table. This helps AI assistants cite the page.",
            }
        ]
    }

    assert _parse_recommendation_items(parsed) == [
        {
            "label": "Add Comparison Table",
            "recommendation": "Add a comparison table. This helps AI assistants cite the page.",
        }
    ]


def test_fallback_recommendation_items_preserves_existing_string_contract():
    scores = {
        "top_recommendations": ["Add customer proof.", "Improve pricing detail."],
        "top_recommendation_labels": ["Customer Proof", "Pricing Detail"],
    }

    assert _fallback_recommendation_items(scores) == [
        {"label": "Customer Proof", "recommendation": "Add customer proof."},
        {"label": "Pricing Detail", "recommendation": "Improve pricing detail."},
    ]


def test_synthesize_recommendations_wrapper_returns_strings(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    scores = {"top_recommendations": ["Add customer proof."], "top_recommendation_labels": ["Proof"]}

    assert synthesize_recommendations(scores, None) == ["Add customer proof."]