---
title: List tests
description: List the saved tests of the account, newest first, with filters and cursor pagination.
---

Lists the saved tests of the account, newest first.

Use it to find a test and its ID before you read, change or run it. The list
leaves out the prompts and gives their number instead. [Get test](get.md) returns
them.

## Endpoint

```http
GET /v1/tests
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
tests:read
```

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `limit` | integer | No | Number of tests to return. Clamped between 1 and 100. Defaults to 50. |
| `test_type` | string | No | Filter to `ai_citations` or `content_intelligence`. |
| `brand_name` | string | No | Filter to tests of this brand. The whole name has to match, in any case. |
| `starting_after` | string | No | ID of the last test of the previous page. Returns the tests after it. |

## Example request

```bash
curl -s "http://localhost:8000/v1/tests?limit=20&test_type=ai_citations" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/tests",
    headers=HEADERS,
    params={"limit": 20, "test_type": "ai_citations"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const params = new URLSearchParams({ limit: "20", test_type: "ai_citations" });
const resp = await fetch(`${API}/v1/tests?${params}`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "tests": [
    {
      "id": "11111111-1111-1111-1111-111111111111",
      "name": "Hiking jackets",
      "url": "https://www.example.com/jackets",
      "test_type": "ai_citations",
      "schedule": "weekly",
      "status": "completed",
      "last_run": "2026-12-21T09:05:12.482113+00:00",
      "brand_name": "Acme Outdoor",
      "prompt_count": 2,
      "platforms": ["openai", "perplexity"],
      "models": {},
      "competitors": ["Northwind Outfitters"],
      "tags": [],
      "language": "en",
      "country": "US",
      "alert_threshold": 20,
      "notify": true,
      "created_at": "2026-12-21T09:00:00+00:00",
      "updated_at": "2026-12-21T09:05:12.482113+00:00",
      "ai_platforms": "openai,perplexity"
    }
  ],
  "has_more": false,
  "next_starting_after": null
}
```

[Get test](get.md#response-fields) describes the fields of a test. When
`has_more` is `true`, send `next_starting_after` as `starting_after` to read the
next page. See [Pagination](../../reference/pagination.md).

## Errors

| Status | Meaning |
|---|---|
| `400` | Unsupported `test_type`, or `starting_after` does not match a test of the account. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:read`. |
| `422` | `limit` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
