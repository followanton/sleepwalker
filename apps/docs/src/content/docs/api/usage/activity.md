---
title: Activity
description: Read recent account activity across saved tests and infrastructure runs, including source, status, and credits.
---

Returns compact recent account activity across saved tests and infrastructure runs.

The Activity endpoint is for operational timelines: what ran, where it came from, what status it reached, and where to read details. It is not a full analysis result endpoint.

## Endpoint

```http
GET /v1/activity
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
| `limit` | integer | No | Number of activity items. Clamped between 1 and 100. Defaults to 20. |
| `kind` | string | No | One of `all`, `saved_test_run`, `visibility_run`, or `content_run`. Defaults to `all`. |

## Example request

```bash
curl -s "http://localhost:8000/v1/activity?limit=10&kind=all" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/activity",
    headers=HEADERS,
    params={"limit": 10, "kind": "all"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/activity?limit=10&kind=all`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "items": [
    {
      "activity_id": "visibility_run:6a75b22b-...",
      "kind": "visibility_run",
      "run_id": "6a75b22b-...",
      "status": "completed",
      "source": "api",
      "created_at": "2026-06-10T12:30:00Z",
      "completed_at": "2026-06-10T12:31:10Z",
      "url": "https://www.example.com",
      "test_id": null,
      "test_name": null,
      "test_type": "ai_citations",
      "test_type_label": "AI Visibility",
      "brand_name": "Acme Outdoor",
      "summary": {
        "requested_probe_count": 4,
        "succeeded_probe_count": 4,
        "mention_rate": 50,
        "overall_score": 50,
        "overall_band": "Good",
        "settled_credits": "4.00"
      },
      "detail_endpoint": "/v1/visibility/runs/6a75b22b-...",
      "result_endpoint": "/v1/visibility/runs/6a75b22b-...?include_probes=true&include_results=true"
    }
  ],
  "limit": 10,
  "kind": "all",
  "available_kinds": [
    "all",
    "content_run",
    "saved_test_run",
    "visibility_run"
  ]
}
```

## Activity kinds

| Kind | Meaning |
|---|---|
| `saved_test_run` | A run of an existing saved test. |
| `visibility_run` | A direct AI Visibility infrastructure run. |
| `content_run` | A direct Content Intelligence infrastructure run. |

## Notes

- Direct `visibility_run` and `content_run` rows provide status/result endpoints for polling and compact results.
- `saved_test_run` rows provide a test detail endpoint and `result_endpoint: null`. Open the full saved report in the console.
- The Activity endpoint only returns recent operational rows. Use the console for full analysis views.

## Errors

| Status | Meaning |
|---|---|
| `400` | Unsupported `kind`. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`. |
| `422` | `limit` has the wrong type. |
| `503` | Activity storage is temporarily unavailable. |

API-key rate limits are documented in [Errors](../../reference/errors.md).
