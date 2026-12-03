---
title: Discover trends
description: Discover industry and content trends for a URL before scoring it or using the trends in another API request.
---

Discovers compact industry/content trends for one URL.

Use this before scoring when you want to inspect the trends or reuse the same trends in a separate score call.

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
| `extraction_mode` | string | No | Accepts `ssr`, `csr`, or `full`. The current one-off endpoint always executes static SSR extraction; the other values remain accepted for compatibility. Defaults to `ssr`. |
| `language` | string | No | Language code. Defaults to `en`. |
| `country` | string | No | Country/market code. Defaults to `US`. |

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
    "citations": [],
    "citation_count": 0,
    "analysis_date": "2026-06-10",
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

- Trend discovery returns up to 5 trends.
- Citations are compact and capped.
- To reuse the result with [Score content](score-content.md), copy `trend_discovery.industry` and `trend_discovery.trends` into the score request's top-level `industry` and `trends` fields.

## Credits

A successful trend discovery costs 1 credit. If the page is blocked,
unavailable or has too little content, the response includes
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
| `403` | API key is missing `content_intelligence:trends:discover`. |
| `422` | `url` is missing, or a request field has the wrong type. |
| `503` | Credit storage is temporarily unavailable. Try again shortly. |

Extraction/provider failures and API-key rate limits are documented in [Errors](../../reference/errors.md).
