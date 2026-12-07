---
title: List content runs
description: List persisted Content Intelligence runs for the authenticated account, with status filtering and cursor pagination.
---

Lists direct Content Intelligence runs for the authenticated user.

It lists saved direct URL Content Intelligence runs created through the API, MCP or CLI.

## Endpoint

```http
GET /v1/content-intelligence/runs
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
| `status` | string | No | Filter by run status. |
| `limit` | integer | No | Number of runs to return. Clamped between 1 and 100. Defaults to 20. |
| `starting_after` | string | No | Cursor run ID from the previous page. |

Results are sorted by `created_at` descending.

## Example request

```bash
curl -s "http://localhost:8000/v1/content-intelligence/runs?limit=20" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/content-intelligence/runs",
    headers=HEADERS,
    params={"limit": 20},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/content-intelligence/runs?limit=20`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "runs": [
    {
      "run_id": "33333333-...",
      "status": "completed",
      "source": "api",
      "created_at": "2026-06-10T12:30:00Z",
      "started_at": "2026-06-10T12:30:04Z",
      "completed_at": "2026-06-10T12:30:38Z",
      "url": "https://www.example.com",
      "language": "en",
      "country": "US",
      "analysis_depth": "score",
      "overall_score": 76,
      "overall_band": "Good",
      "estimated_credits": "3.00",
      "settled_credits": "3.00",
      "explanation": "Run completed."
    }
  ],
  "limit": 20,
  "has_more": false,
  "next_starting_after": null
}
```

See [Pagination](../../reference/pagination.md) for cursor behavior.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `400` | Invalid cursor. |
| `403` | API key is missing `runs:read`, or this action is unavailable. |
| `422` | `limit` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
