---
title: Create content run
description: Queue a Content Intelligence run for a URL, then poll it and read the stored result.
---

Queues a Content Intelligence run for one page.

Sleepwalker stores the run, so you can poll for its result and read it again later. Use [Score content](score-content.md) for an immediate score that is not stored. To repeat the same check every day or every week, create a [saved test](../tests/create.md) instead.

Successful create requests return `200 OK` with the queued run handle.

## Endpoint

```http
POST /v1/content-intelligence/runs
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
content_intelligence:runs:create
```

Use `runs:read` as well if the same key will poll the run.

## Request body

| Field | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | URL to analyze. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |
| `analysis_depth` | string | No | `score` or `full`. Defaults to `full`. |
| `idempotency_key` | string | No | Retry-safe key. Maximum 160 characters, without line breaks or other control characters. |

See [Enums](../../reference/enums.md) for statuses and code formats.

## Analysis depth

| Depth | Use when | Credits |
|---|---|---:|
| `score` | You need the page score, trend scores, freshness, sufficiency, and top recommendations. | 3 |
| `full` | You also want to know which AI prompts the page could answer, how well it answers them and what is missing. The recommendations take this into account. | 6 |

## Example request

```bash
curl -s http://localhost:8000/v1/content-intelligence/runs \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "language": "en",
    "country": "US",
    "analysis_depth": "score",
    "idempotency_key": "acme-content-1"
  }'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/content-intelligence/runs",
    headers=HEADERS,
    json={
        "url": "https://www.example.com",
        "language": "en",
        "country": "US",
        "analysis_depth": "score",
        "idempotency_key": "acme-content-1",
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/content-intelligence/runs`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
    language: "en",
    country: "US",
    analysis_depth: "score",
    idempotency_key: "acme-content-1",
  }),
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "action_decision_id": "9c2d4e6f-0000-0000-0000-000000000000",
  "run_id": "33333333-3333-3333-3333-333333333333",
  "status": "queued",
  "estimated_credits": "3.00",
  "analysis_depth": "score"
}
```

## Polling

Poll [Get content run](get-run.md) until `status` is `completed` or `failed`.

```bash
curl -s "http://localhost:8000/v1/content-intelligence/runs/33333333-3333-3333-3333-333333333333?include_result=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

Recommended polling interval: 10 to 30 seconds.

## Credits

A run costs 3 or 6 credits, depending on `analysis_depth`.

The engine reserves the credits when the run is created and returns `402`
when the balance is too low. The run uses them when it returns a score, and
releases them when it fails or the page cannot be read. An engine with
`ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT=false` skips the balance check and
records the cost as an estimate.

See [Credit lifecycle](../../self-hosting/credits.md#credit-lifecycle) for reservation, settlement, and release behavior.

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or unsupported `analysis_depth`. |
| `401` | Missing or invalid API key. |
| `402` | `insufficient_credits`: the balance does not cover the run. |
| `403` | API key is missing `content_intelligence:runs:create`, or Content Intelligence endpoints are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | Required fields are missing, have the wrong type, or violate a declared field bound. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
