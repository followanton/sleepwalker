---
title: List visibility runs
description: List direct AI Visibility runs for the authenticated account, with status filtering and cursor pagination.
---

Lists direct AI Visibility runs for the authenticated user.

It lists runs created through the API, MCP or CLI. Saved test history is available through the saved test report endpoints.

## Endpoint

```http
GET /v1/visibility/runs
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
curl -s "http://localhost:8000/v1/visibility/runs?limit=20" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/visibility/runs",
    headers=HEADERS,
    params={"limit": 20},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/visibility/runs?limit=20`, {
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
      "run_id": "6a75b22b-...",
      "status": "completed",
      "source": "api",
      "created_at": "2026-06-10T12:30:00Z",
      "started_at": "2026-06-10T12:30:05Z",
      "completed_at": "2026-06-10T12:31:10Z",
      "url": "https://www.example.com",
      "target_entity": "Acme Outdoor",
      "language": "en",
      "country": "US",
      "requested_probe_count": 4,
      "queued_probe_count": 4,
      "running_probe_count": 0,
      "succeeded_probe_count": 4,
      "errored_probe_count": 0,
      "cancelled_probe_count": 0,
      "estimated_credits": "4.00",
      "settled_credits": "4.00",
      "summary": {
        "mention_rate": 50,
        "overall_score": 50,
        "overall_band": "Good",
        "brand_mentions": 2,
        "citation_mentions": 1
      }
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
