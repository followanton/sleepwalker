---
title: List tests
description: List saved AI Visibility and Content Intelligence tests for the authenticated account, with test-type and brand filters.
---

Lists saved AI Visibility and Content Intelligence tests owned by the authenticated user.

Use it in dashboards, agents and integrations that need to find existing saved tests before reading their results.

Only AI Visibility and Content Intelligence tests are included.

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
| `limit` | integer | No | Number of tests to return. Clamped between 1 and 50. Defaults to 50. |
| `test_type` | string | No | Filter to `ai_citations` or `content_intelligence`. |
| `brand_name` | string | No | Exact brand-name filter after normalization. |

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
      "id": "47d0f0e2-...",
      "name": "Homepage",
      "brand_name": "Acme Outdoor",
      "test_type": "ai_citations",
      "url": "https://www.example.com",
      "created_at": "2026-06-01T10:00:00Z",
      "updated_at": "2026-06-04T09:00:00Z"
    }
  ],
  "excluded_test_types": ["technical_monitoring"]
}
```

The test objects can include more fields, depending on the test type. Treat unknown fields as additive.

## Errors

| Status | Meaning |
|---|---|
| `400` | Unsupported `test_type`. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:read`. |
| `422` | `limit` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
