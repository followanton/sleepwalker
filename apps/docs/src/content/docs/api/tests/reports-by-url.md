---
title: Reports by URL
description: Find the saved tests of a page and summaries of their recent runs, without knowing a test ID.
---

Finds the saved tests of a page and returns summaries of their recent runs.

Use it when you know the address of a page but not whether the account already
has results for it.

## Endpoint

```http
GET /v1/reports/by-url
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
runs:read
```

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | Page to look up. The match ignores the scheme, `www.`, a slash at the end and the query string. |
| `test_type` | string | No | Filter to `ai_citations` or `content_intelligence`. |
| `days` | integer | No | How many days to look back. Clamped between 1 and 365. Defaults to 90. |
| `limit` | integer | No | Runs per matched test. Clamped between 1 and 20. Defaults to 5. |

## Example request

```bash
curl -s "http://localhost:8000/v1/reports/by-url?url=https%3A%2F%2Fwww.example.com%2Fjackets&limit=3" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/reports/by-url",
    headers=HEADERS,
    params={"url": "https://www.example.com/jackets", "limit": 3},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const params = new URLSearchParams({
  url: "https://www.example.com/jackets",
  limit: "3",
});
const resp = await fetch(`${API}/v1/reports/by-url?${params}`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "url": "https://www.example.com/jackets",
  "test_type": null,
  "days": 90,
  "limit": 3,
  "match_count": 1,
  "matches": [
    {
      "test": {
        "id": "11111111-1111-1111-1111-111111111111",
        "name": "Hiking jackets",
        "url": "https://www.example.com/jackets",
        "test_type": "ai_citations",
        "schedule": "weekly",
        "status": "completed",
        "match_type": "normalized_url"
      },
      "runs": [
        {
          "run_id": "55555555-5555-5555-5555-555555555555",
          "test_id": "11111111-1111-1111-1111-111111111111",
          "test_name": "Hiking jackets",
          "test_type": "ai_citations",
          "url": "https://www.example.com/jackets",
          "status": "completed",
          "created_at": "2026-12-21T09:05:12.482113+00:00",
          "previous_run_id": "66666666-6666-6666-6666-666666666666",
          "meaningful_change": true,
          "meaningful_change_reasons": ["mention rate changed by -25 points"],
          "mention_rate": 50,
          "overall_score": 50,
          "overall_band": "Good",
          "platform_rates": { "openai": 50, "perplexity": 50 },
          "mentioned_count": 2,
          "total_prompts": 4,
          "errored_count": 0,
          "top_competitor": "Northwind Outfitters",
          "top_cited_domains": [{ "domain": "example.org", "count": 3 }],
          "delta_mention_rate": -25,
          "platform_deltas": { "openai": 0, "perplexity": -50 }
        }
      ]
    }
  ]
}
```

The example is shortened. `test` holds every field of
[Get test](get.md#response-fields) except `prompts`. Without a matching test,
`match_count` is `0` and `matches` is empty.

The run summaries of the two types share the first fields. The others depend on
the type:

| Type | Fields |
|---|---|
| Both | `run_id`, `test_id`, `test_name`, `test_type`, `url`, `status`, `created_at`, `previous_run_id`, `meaningful_change`, `meaningful_change_reasons`, `overall_score`, `overall_band` |
| `ai_citations` | `mention_rate`, `platform_rates`, `mentioned_count`, `total_prompts`, `attempted_count`, `errored_count`, `top_competitor`, `competitor_mentions_top_10`, `top_cited_domains`, `delta_mention_rate`, `platform_deltas` |
| `content_intelligence` | `page_type`, `industry`, `content_depth_score`, `content_depth_verdict`, `freshness_score`, `top_recommendations`, `top_gaps`, `new_meaningful_trends_count`, `delta_overall_score`, `band_changed` |

## Notes

- The changes (`delta_mention_rate`, `platform_deltas` and
  `delta_overall_score`) compare a run with the one before it. They are `null`
  or empty when one of the two runs got no answers or no score, and they can be
  for the oldest run in the answer.
- `mention_rate` is `null` when every question of a run failed. A platform that
  only failed is missing in `platform_rates`.
- `total_prompts` counts the answers a platform returned: prompts times
  platforms, without failed ones.
- This endpoint reads runs of saved tests only. For runs you started directly,
  use [List visibility runs](../visibility/list-runs.md) or
  [List content runs](../content-intelligence/list-runs.md).
- To read the complete result of one of these runs, use its `test_id` and
  `run_id` with [Read results](runs.md).

## Errors

| Status | Meaning |
|---|---|
| `400` | Empty or invalid URL, or unsupported `test_type`. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`. |
| `422` | `url` is missing, or a query parameter has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
