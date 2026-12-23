---
title: Activity
description: Read the recent runs of an account, saved tests and direct runs together, with source, status and main numbers.
---

Returns the recent runs of the account in one list: runs of saved tests, direct AI Visibility runs and direct Content Intelligence runs.

Use it to see what ran, where it came from, how it ended and where to read the result. It returns the main numbers of each run, not the full analysis.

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
| `limit` | integer | No | Number of runs to return. Clamped between 1 and 100. Defaults to 20. |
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
      "activity_id": "visibility_run:22222222-2222-2222-2222-222222222222",
      "kind": "visibility_run",
      "run_id": "22222222-2222-2222-2222-222222222222",
      "status": "completed",
      "source": "api",
      "created_at": "2026-12-21T12:30:00.204815+00:00",
      "started_at": "2026-12-21T12:30:05.113402+00:00",
      "completed_at": "2026-12-21T12:31:10.874209+00:00",
      "url": "https://www.example.com/jackets",
      "test_id": null,
      "test_name": null,
      "test_type": "ai_citations",
      "test_type_label": "AI Visibility",
      "brand_name": "Acme Outdoor",
      "summary": {
        "target_entity": "Acme Outdoor",
        "requested_probe_count": 4,
        "queued_probe_count": 0,
        "running_probe_count": 0,
        "succeeded_probe_count": 4,
        "errored_probe_count": 0,
        "cancelled_probe_count": 0,
        "mention_rate": 50,
        "overall_score": 50,
        "overall_band": "Good",
        "estimated_credits": "4.00",
        "settled_credits": "4.00"
      },
      "detail_endpoint": "/v1/visibility/runs/22222222-2222-2222-2222-222222222222",
      "result_endpoint": "/v1/visibility/runs/22222222-2222-2222-2222-222222222222?include_probes=true&include_results=true"
    },
    {
      "activity_id": "saved_test_run:55555555-5555-5555-5555-555555555555",
      "kind": "saved_test_run",
      "run_id": "55555555-5555-5555-5555-555555555555",
      "status": "completed",
      "source": "saved_test",
      "created_at": "2026-12-21T09:05:12.482113+00:00",
      "started_at": null,
      "completed_at": null,
      "url": "https://www.example.com/jackets",
      "test_id": "11111111-1111-1111-1111-111111111111",
      "test_name": "Hiking jackets",
      "test_type": "ai_citations",
      "test_type_label": "AI Visibility",
      "brand_name": "Acme Outdoor",
      "summary": {
        "mention_rate": 50,
        "overall_score": 50,
        "overall_band": "Good",
        "attempted_count": 4,
        "mentioned_count": 2,
        "total_prompts": 4,
        "errored_count": 0
      },
      "detail_endpoint": "/v1/tests/11111111-1111-1111-1111-111111111111",
      "result_endpoint": "/v1/tests/11111111-1111-1111-1111-111111111111/runs/55555555-5555-5555-5555-555555555555"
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

## Kinds of runs

| Kind | Meaning | Read the result with |
|---|---|---|
| `saved_test_run` | A run of a saved test. | [Read results](../tests/runs.md) |
| `visibility_run` | A direct AI Visibility run. | [Get visibility run](../visibility/get-run.md) |
| `content_run` | A direct Content Intelligence run. | [Get content run](../content-intelligence/get-run.md) |

`result_endpoint` is the path of the full result. `detail_endpoint` is the path
of the run, or of the saved test that it belongs to. The fields of `summary`
depend on the kind of run.

## Errors

| Status | Meaning |
|---|---|
| `400` | Unsupported `kind`. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`. |
| `422` | `limit` has the wrong type. |
| `503` | Activity storage is temporarily unavailable. |

API-key rate limits are documented in [Errors](../../reference/errors.md).
