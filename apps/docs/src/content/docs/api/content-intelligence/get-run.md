---
title: Get content run
description: Read status and optional results for one persisted Content Intelligence run by run ID.
---

Returns status and optional result payload for one direct Content Intelligence run.

## Endpoint

```http
GET /v1/content-intelligence/runs/{run_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
runs:read
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `run_id` | string | Content Intelligence run UUID. |

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `include_result` | boolean | No | Include `ca_result`. Defaults to `false`. |

This endpoint primarily reads direct Content Intelligence runs. For
compatibility it also accepts an owned saved Content Intelligence run ID, but
that fallback returns compact status metadata instead of `ca_result`. Open the
full saved test report in the console.

## Example request

```bash
curl -s "http://localhost:8000/v1/content-intelligence/runs/33333333-0000-0000-0000-000000000000?include_result=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

run_id = "33333333-0000-0000-0000-000000000000"
resp = requests.get(
    f"{API}/v1/content-intelligence/runs/{run_id}",
    headers=HEADERS,
    params={"include_result": "true"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const runId = "33333333-0000-0000-0000-000000000000";
const resp = await fetch(
  `${API}/v1/content-intelligence/runs/${runId}?include_result=true`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "run_id": "33333333-...",
  "action_decision_id": "9c2d4e6f-...",
  "test_id": null,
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
  "explanation": "Run completed.",
  "ca_result": {
    "overall_score": 76,
    "overall_band": "Good",
    "top_recommendations": []
  }
}
```

## Polling pattern

```text
create run -> queued
poll status -> running
poll status -> completed
fetch include_result=true when terminal
```

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or this action is unavailable. |
| `404` | Run was not found or does not belong to the authenticated user. |
| `422` | `include_result` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
