---
title: List content runs
description: List the direct Content Intelligence runs of the authenticated account, with status filtering and cursor pagination.
---

Lists the direct Content Intelligence runs of the authenticated account,
whether they were created through the API, the CLI or an MCP client.

Runs of saved tests are not in this list. Read them with
[Read results](../tests/runs.md) or [Reports by URL](../tests/reports-by-url.md).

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
| `status` | string | No | Filter by [run status](../../reference/enums.md#content-intelligence-run-statuses). |
| `limit` | integer | No | Number of runs to return. Clamped between 1 and 100. Defaults to 20. |
| `starting_after` | string | No | ID of the last run of the previous page. |

The newest runs come first.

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
      "run_id": "33333333-3333-3333-3333-333333333333",
      "status": "completed",
      "source": "api",
      "created_at": "2026-12-21T12:39:55.310492+00:00",
      "started_at": "2026-12-21T12:39:58.902114+00:00",
      "completed_at": "2026-12-21T12:40:10.027731+00:00",
      "url": "https://www.example.com/jackets",
      "language": "en",
      "country": "US",
      "analysis_depth": "score",
      "overall_score": 76,
      "overall_band": "Good",
      "estimated_credits": "3.00",
      "settled_credits": "3.00",
      "explanation": "Content Intelligence score: 'Good'. The page compares materials and prices but does not explain care."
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
| `400` | `invalid_cursor`: `starting_after` does not match a run of the account. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or Content Intelligence endpoints are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | `limit` has the wrong type, or `status` is not a run status. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
