---
title: Create content run
description: Queue a saved Content Intelligence run for a URL, then poll it and review it in the console.
---

Queues a persisted Content Intelligence run for a direct URL.

Use this endpoint when a result should be saved, pollable, visible in Activity, and available to the account later. Use [Score content](score-content.md) for immediate one-off scoring without persistence.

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
| `language` | string | No | Language code. Defaults to `en`. Maximum 20 characters. |
| `country` | string | No | Country/market code. Defaults to `US`. Maximum 20 characters. |
| `analysis_depth` | string | No | `score` or `full`. Defaults to `full`. |
| `idempotency_key` | string | No | Retry-safe key. Maximum 160 characters. |

See [Enums](../../reference/enums.md) for analysis depth, status, and code formats.

## Analysis depth

| Depth | Use when | Credits |
|---|---|---:|
| `score` | You need the page score, trend scores, freshness, sufficiency, and top recommendations. | 3 |
| `full` | You need the complete Content Intelligence synthesis path. | 6 |

Use `score` for a compact saved analysis. Use `full` when you need the complete Content Intelligence result.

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
  "action_decision_id": "9c2d4e6f-...",
  "run_id": "414cee1a-...",
  "status": "queued",
  "estimated_credits": "3.00",
  "analysis_depth": "score"
}
```

## Polling

Poll [Get content run](get-run.md) until the status is terminal.

```bash
curl -s "http://localhost:8000/v1/content-intelligence/runs/414cee1a-0000-0000-0000-000000000000?include_result=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

Recommended polling interval: 10 to 30 seconds.

## Credits

Saved Content Intelligence runs cost credits based on `analysis_depth`.

The engine reserves the credits when the run is created and returns `402`
when the balance is too low. The run settles them when it completes and
releases them when it fails. An instance with
`ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT=false` skips the balance check and
records the cost as an estimate.

See [Credit Lifecycle](../../self-hosting/credits.md#credit-lifecycle) for reservation, settlement, and release behavior.

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or unsupported analysis depth. |
| `401` | Missing or invalid API key. |
| `402` | Insufficient credits. |
| `403` | API key is missing `content_intelligence:runs:create`, or this action is unavailable. |
| `422` | Required fields are missing, have the wrong type, or violate a declared field bound. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
