---
title: Discover trends
description: Discover industry and content trends for a URL before scoring it or using the trends in another API request.
---

Discovers the industry of a page and the content trends that matter for it.

Use this before scoring when you want to look at the trends first, or use the same trends to score several pages.

## Endpoint

```http
POST /v1/content-intelligence/trends/discover
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
content_intelligence:trends:discover
```

## Request body

| Field | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | Page URL to analyze. |
| `extraction_mode` | string | No | You can leave this out. `ssr`, `csr` and `full` are accepted, but Sleepwalker always reads the HTML that the server sends and does not run JavaScript. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |

See [Enums](../../reference/enums.md) for language and country code formats.

## Example request

```bash
curl -s http://localhost:8000/v1/content-intelligence/trends/discover \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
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
    f"{API}/v1/content-intelligence/trends/discover",
    headers=HEADERS,
    json={
        "url": "https://www.example.com",
        "language": "en",
        "country": "US",
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/content-intelligence/trends/discover`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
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
  "trend_discovery": {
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
    "citations": ["https://www.example.org/guides/jacket-care"],
    "citation_count": 1,
    "model": "sonar",
    "tokens_used": 812,
    "elapsed_seconds": 3.2,
    "analysis_date": "2026-12-21T12:40:03.118224+00:00",
    "error": null,
    "billing": {
      "billable": true,
      "credit_action": "content_intelligence.trends.discover",
      "estimated_credits": "1.00",
      "credits_enforced": true,
      "reason": "trend_discovery_completed",
      "status": "settled",
      "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000013",
      "reserved_credits": "1.00",
      "settled_credits": "1.00",
      "released_credits": "0.00"
    },
    "payload_limits": {
      "content_view_returned": false,
      "raw_extraction_returned": false,
      "raw_llm_response_returned": false,
      "max_trend_count": 5,
      "max_citation_count": 10
    }
  }
}
```

## Notes

- Trend discovery returns up to 5 trends and up to 10 citations.
- To reuse the result with [Score content](score-content.md), copy `trend_discovery.industry` and `trend_discovery.trends` into the score request's top-level `industry` and `trends` fields.

## Credits

A successful trend discovery costs 1 credit. If the page is blocked,
unavailable or has too little content, the response has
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
| `403` | API key is missing `content_intelligence:trends:discover`, or page actions are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | `url` is missing, or a request field has the wrong type. |
| `429` | `too_many_active_actions`: the account already has three page actions in progress. |

Page and provider failures, API-key rate limits and temporary server errors are documented in [Errors](../../reference/errors.md).
