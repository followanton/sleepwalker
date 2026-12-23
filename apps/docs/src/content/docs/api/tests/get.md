---
title: Get test
description: Read the settings of one saved test by ID, including its prompts and schedule.
---

Returns the settings of one saved test, including its prompts.

It does not return results. [Read results](runs.md) does.

## Endpoint

```http
GET /v1/tests/{test_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
tests:read
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `test_id` | string | Saved test UUID. |

## Example request

```bash
curl -s "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/tests/11111111-1111-1111-1111-111111111111",
    headers=HEADERS,
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(
  `${API}/v1/tests/11111111-1111-1111-1111-111111111111`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "status": "completed",
    "last_run": "2026-12-21T09:05:12.482113+00:00",
    "brand_name": "Acme Outdoor",
    "prompt_count": 2,
    "prompts": [
      "What are the best waterproof hiking jackets?",
      "Which brands make durable hiking jackets?"
    ],
    "platforms": ["openai", "perplexity"],
    "models": {},
    "competitors": ["Northwind Outfitters"],
    "tags": [],
    "language": "en",
    "country": "US",
    "alert_threshold": 20,
    "notify": true,
    "created_at": "2026-12-21T09:00:00+00:00",
    "updated_at": "2026-12-21T09:05:12.482113+00:00",
    "ai_platforms": "openai,perplexity"
  }
}
```

## Response fields

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Saved test UUID. |
| `name` | string | Name of the test. |
| `url` | string | Address of the page it checks. |
| `test_type` | string | `ai_citations` or `content_intelligence`. |
| `schedule` | string or null | `daily`, `weekly` or `null` for no schedule. |
| `status` | string | `idle` before the first run. After that, how the last run ended, or `running`. See [saved test statuses](../../reference/enums.md#saved-test-statuses). |
| `last_run` | string or null | When the last finished run started. `null` before the first run. |
| `brand_name` | string or null | Brand it looks for. |
| `prompt_count` | integer | Number of prompts. |
| `prompts` | array of strings | The prompts. [List tests](list.md) and [Reports by URL](reports-by-url.md) leave them out. |
| `platforms` | array of strings | Platforms it asks. |
| `models` | object | Model or role chosen for a platform. Platforms without an entry use their default model. |
| `competitors` | array of strings | Competitors it counts. |
| `tags` | array of strings | Your labels. |
| `language`, `country` | string | Language and market of the questions. |
| `alert_threshold` | integer or null | When a scheduled run sends an alert. See [Alert threshold](create.md#alert-threshold). |
| `notify` | boolean | Whether this test may send alert emails. |
| `created_at`, `updated_at` | string | When the test was created and last changed. A run also updates `updated_at`. |
| `ai_platforms` | string or null | `platforms` as comma-separated text, the name of this field before version 0.2.0. New clients should read `platforms`. |

A `content_intelligence` test has no brand, prompts, platforms, models or
competitors. Those fields are `null`, `0` or empty.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:read`. |
| `404` | Test was not found or does not belong to the authenticated account. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
