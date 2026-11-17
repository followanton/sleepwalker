---
title: Get visibility run
description: Read status, probes, and optional results for a direct AI Visibility run by run ID.
---

Returns status and optional compact results for one direct AI Visibility run.

## Endpoint

```http
GET /v1/visibility/runs/{run_id}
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
| `run_id` | string | AI Visibility run UUID. |

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `include_probes` | boolean | No | Include compact probe rows. Defaults to `false`. |
| `include_results` | boolean | No | Include compact `ca_result` payload. Defaults to `false`. |
| `results_offset` | integer | No | With `include_results`, skip this many results. Defaults to `0`. |
| `results_limit` | integer | No | With `include_results`, return at most this many results (max 400). Omit for all. |

Large runs serialize to hundreds of kilobytes with `include_results`; page them with `results_offset` and `results_limit`. `ca_result` reports `results_total`, `results_offset`, and `results_returned`, and its `summary` and totals always describe the full run regardless of paging.

## Example request

```bash
curl -s "http://localhost:8000/v1/visibility/runs/6a75b22b-0000-0000-0000-000000000000?include_probes=true&include_results=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

run_id = "6a75b22b-0000-0000-0000-000000000000"
resp = requests.get(
    f"{API}/v1/visibility/runs/{run_id}",
    headers=HEADERS,
    params={"include_probes": "true", "include_results": "true"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const runId = "6a75b22b-0000-0000-0000-000000000000";
const resp = await fetch(
  `${API}/v1/visibility/runs/${runId}?include_probes=true&include_results=true`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "run_id": "6a75b22b-...",
  "action_decision_id": "9c2d4e6f-...",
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
  "reserved_credits": "0.00",
  "settled_credits": "4.00",
  "summary": {
    "mention_rate": 50,
    "overall_score": 50,
    "overall_band": "Good",
    "brand_mentions": 2,
    "citation_mentions": 1
  },
  "ca_result": {
    "platforms": {}
  },
  "probes": [
    {
      "prompt": "What are the best waterproof hiking jackets?",
      "platform": "perplexity",
      "status": "succeeded"
    }
  ]
}
```

## Summary counts

| Field | Meaning |
|---|---|
| `mention_rate` | Percentage of successful probe responses where the target entity was mentioned. |
| `overall_score` | Same value as `mention_rate`, exposed for shared run summaries. |
| `overall_band` | AI Visibility summary band for the mention rate. |
| `brand_mentions` | Number of successful probe responses where the target entity was mentioned in the answer body. |
| `citation_mentions` | Number of successful probe responses where the target entity, URL, or domain appeared in cited sources. |

Probe counters are reported separately so a zero-mention run can be distinguished from a run that failed to execute.

## Polling pattern

```text
create run -> queued
poll status -> running
poll status -> completed
fetch include_results=true when terminal
```

Recommended polling interval: 10 to 30 seconds.

Most small runs complete within a few minutes. Larger runs depend on probe count and platform availability.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or this action is unavailable. |
| `404` | Run was not found or does not belong to the authenticated user. |
| `422` | An include or paging query parameter has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
