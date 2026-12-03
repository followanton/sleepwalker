---
title: Score content
description: Score a URL for trend coverage, content quality, and recommendations without creating a persisted run.
---

Scores one URL with Content Intelligence without saving a run.

Use this when an agent needs a quick content-quality answer immediately. Use [Create content run](create-run.md) when you need a persisted result in the account.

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
| `extraction_mode` | string | No | Accepts `ssr`, `csr`, or `full`. The current one-off endpoint always executes static SSR extraction; the other values remain accepted for compatibility. Defaults to `ssr`. |
| `industry` | string | No | Optional industry label. |
| `trends` | object[] | No | Optional trend set to score against. If omitted, Sleepwalker generates the trend set for the score. |
| `language` | string | No | Language code. Defaults to `en`. |
| `country` | string | No | Country/market code. Defaults to `US`. |

See [Enums](../../reference/enums.md) for language and country code formats.

Sleepwalker uses at most the first five supplied trend objects with a non-empty
`topic`. Objects without a usable topic are ignored. If no usable supplied
trends remain, the endpoint discovers trends internally and uses the 3-credit
mode.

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
    "overall_score_note": "Strong coverage with room for care and repair advice.",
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
    "analysis_date": "2026-06-10",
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

## Credits

| Mode | Credits |
|---|---:|
| Score with `trends` | 2 |
| Score without `trends` | 3 |

If the page is blocked, unavailable or cannot be scored, the response includes
`billing.billable: false` and costs nothing.

The engine reserves the credits before it fetches the page, returns `402`
when the balance is too low, and settles or releases the reservation when the
work ends. An instance with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false`
skips the balance check and only reports the estimate, with
`credits_enforced: false`. See
[Credits](../../self-hosting/credits.md#enforcement).

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or unsupported `extraction_mode`. |
| `401` | Missing or invalid API key. |
| `402` | Insufficient credits. |
| `403` | API key is missing `content_intelligence:content:score`. |
| `422` | `url` is missing, or a request field has the wrong type. |
| `503` | Credit storage is temporarily unavailable. Try again shortly. |

Extraction/provider failures and API-key rate limits are documented in [Errors](../../reference/errors.md).
