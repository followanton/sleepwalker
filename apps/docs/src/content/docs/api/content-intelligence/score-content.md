---
title: Score content
description: Score a URL for trend coverage and content quality, with recommendations, without storing a run.
---

Scores one URL with Content Intelligence and returns the result at once, without storing it.

Use this when an agent or a script needs an answer right away. Use [Create content run](create-run.md) when you want to read the result again later.

## Endpoint

```http
POST /v1/content-intelligence/content/score
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
content_intelligence:content:score
```

## Request body

| Field | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | Page URL to score. |
| `extraction_mode` | string | No | You can leave this out. `ssr`, `csr` and `full` are accepted, but Sleepwalker always reads the HTML that the server sends and does not run JavaScript. |
| `industry` | string | No | Industry of the page. Used together with `trends`. |
| `trends` | object[] | No | Trends to score against. Without them, Sleepwalker discovers trends first. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |

See [Enums](../../reference/enums.md) for language and country code formats.

A trend is an object with `topic`, `description`, `relevance` and
`opportunity`, as [Discover trends](discover-trends.md) returns it. Sleepwalker
reads the first five and ignores those without a `topic`. If none is left, it
discovers trends itself and the request costs 3 credits.

## Example request

```bash
curl -s http://localhost:8000/v1/content-intelligence/content/score \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "industry": "Outdoor gear retail",
    "trends": [
      {
        "topic": "Waterproof jacket care",
        "description": "Shoppers ask how to wash and re-proof waterproof jackets.",
        "relevance": "high",
        "opportunity": "Add a step-by-step care guide."
      }
    ],
    "language": "en",
    "country": "US"
  }'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/content-intelligence/content/score",
    headers=HEADERS,
    json={
        "url": "https://www.example.com",
        "industry": "Outdoor gear retail",
        "trends": [
            {
                "topic": "Waterproof jacket care",
                "description": "Shoppers ask how to wash and re-proof waterproof jackets.",
                "relevance": "high",
                "opportunity": "Add a step-by-step care guide.",
            }
        ],
        "language": "en",
        "country": "US",
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/content-intelligence/content/score`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
    industry: "Outdoor gear retail",
    trends: [
      {
        topic: "Waterproof jacket care",
        description: "Shoppers ask how to wash and re-proof waterproof jackets.",
        relevance: "high",
        opportunity: "Add a step-by-step care guide.",
      },
    ],
    language: "en",
    country: "US",
  }),
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "content_score": {
    "url": "https://www.example.com",
    "extraction_mode": "ssr",
    "engine_mode": "ssr_only",
    "http_status": 200,
    "language": "en",
    "country": "US",
    "industry": "Outdoor gear retail",
    "trends": [
      {
        "topic": "Waterproof jacket care",
        "description": "Shoppers ask how to wash and re-proof waterproof jackets.",
        "relevance": "high",
        "opportunity": "Add a step-by-step care guide."
      }
    ],
    "trend_count": 1,
    "trend_source": "provided",
    "page_type": "homepage",
    "scope": "Introduces the Acme Outdoor range of jackets, tents and packs.",
    "sufficiency": {
      "verdict": "strong",
      "score": 82,
      "reasoning": "The page covers the product range, sizing and warranty."
    },
    "freshness": {
      "score": 78,
      "reasoning": "The page looks current but shows no dates on its buying advice."
    },
    "trend_scores": [
      {
        "topic": "Waterproof jacket care",
        "topic_label": "Waterproof Jacket Care",
        "canonical_id": "waterproof-jacket-care",
        "relevance": 98,
        "coverage": 88,
        "gap": "The page sells jackets but never explains how to care for them.",
        "recommendation_label": "Add a Care Guide",
        "recommendation": "Add a short care guide for washing and re-proofing jackets."
      }
    ],
    "trend_score_count": 1,
    "overall_score": 81,
    "overall_band": "Good",
    "overall_score_note": null,
    "top_recommendations": [
      "Add a jacket care guide.",
      "Compare tent weights and pack sizes.",
      "Explain the repair and warranty process."
    ],
    "top_recommendation_labels": [
      "Add a Care Guide",
      "Compare Tent Specs",
      "Explain Repairs"
    ],
    "model": "gpt-5.4-mini",
    "tokens_used": 2410,
    "elapsed_seconds": 6.1,
    "analysis_date": "2026-12-21T12:40:09.480121+00:00",
    "error": null,
    "billing": {
      "billable": true,
      "credit_action": "content_intelligence.content.score",
      "estimated_credits": "2.00",
      "credits_enforced": true,
      "reason": "content_scoring_completed",
      "status": "settled",
      "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000014",
      "reserved_credits": "2.00",
      "settled_credits": "2.00",
      "released_credits": "0.00"
    },
    "payload_limits": {
      "content_view_returned": false,
      "raw_extraction_returned": false,
      "raw_llm_response_returned": false,
      "max_trend_count": 5,
      "max_trend_score_count": 5,
      "max_recommendation_count": 3
    }
  }
}
```

[Get content run](get-run.md#result-fields) explains the scores and bands.

## Credits

| Mode | Credits |
|---|---:|
| Score with `trends` | 2 |
| Score without `trends` | 3 |

If the page is blocked, unavailable or cannot be scored, the response has
`billing.billable: false` and costs nothing. See
[Pages that cannot be analyzed](../../reference/errors.md#pages-that-cannot-be-analyzed).

The engine reserves the credits before it fetches the page, returns `402`
when the balance is too low, and settles or releases the reservation when the
work ends. An engine with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false`
skips the balance check and only reports the estimate, with
`credits_enforced: false`. See
[Credits](../../self-hosting/credits.md#enforcement).

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or unsupported `extraction_mode`. |
| `401` | Missing or invalid API key. |
| `402` | `insufficient_credits`: the balance does not cover the action. |
| `403` | API key is missing `content_intelligence:content:score`, or page actions are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | `url` is missing, a request field has the wrong type, or `trends` has more than 20 entries. |
| `429` | `too_many_active_actions`: the account already has three page actions in progress. |

Page and provider failures, API-key rate limits and temporary server errors are documented in [Errors](../../reference/errors.md).
