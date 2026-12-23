---
title: List visibility runs
description: List direct AI Visibility runs for the authenticated account, with status filtering and cursor pagination.
---

Lists the direct AI Visibility runs of the authenticated account, whether they
were created through the API, the CLI or an MCP client.

Runs of saved tests are not in this list. Read them with
[Read results](../tests/runs.md) or [Reports by URL](../tests/reports-by-url.md).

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
| `status` | string | No | Filter by [run status](../../reference/enums.md#ai-visibility-run-statuses). |
| `limit` | integer | No | Number of runs to return. Clamped between 1 and 100. Defaults to 20. |
| `starting_after` | string | No | ID of the last run of the previous page. |

The newest runs come first.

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
      "run_id": "22222222-2222-2222-2222-222222222222",
      "status": "completed",
      "source": "api",
      "created_at": "2026-12-21T12:30:00.204815+00:00",
      "started_at": "2026-12-21T12:30:05.113402+00:00",
      "completed_at": "2026-12-21T12:31:10.874209+00:00",
      "url": "https://www.example.com/jackets",
      "target_entity": "Acme Outdoor",
      "language": "en",
      "country": "US",
      "requested_probe_count": 4,
      "queued_probe_count": 0,
      "running_probe_count": 0,
      "succeeded_probe_count": 4,
      "errored_probe_count": 0,
      "cancelled_probe_count": 0,
      "estimated_credits": "4.00",
      "settled_credits": "4.00",
      "summary": {
        "total_prompts": 4,
        "mentioned_count": 2,
        "mention_rate": 50,
        "errored_count": 0,
        "attempted_count": 4,
        "brand_in_body_count": 2,
        "brand_in_citations_count": 0,
        "url_in_citations_count": 1,
        "domain_in_citations_count": 1,
        "overall_score": 50,
        "overall_band": "Good"
      }
    }
  ],
  "limit": 20,
  "has_more": false,
  "next_starting_after": null
}
```

[Get visibility run](get-run.md#summary-fields) explains the fields of
`summary`. It is empty until the run has finished, and it can stay empty for a
cancelled run. See [Pagination](../../reference/pagination.md) for cursor
behavior.

## Errors

| Status | Meaning |
|---|---|
| `400` | `invalid_cursor`: `starting_after` does not match a run of the account. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or AI Visibility endpoints are turned off (`ENABLE_VISIBILITY_ACTION_ENDPOINTS=false`). |
| `422` | `limit` has the wrong type, or `status` is not a run status. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
