---
title: Change test
description: Change the settings of a saved test, or start and stop its schedule.
---

Changes the fields you send and leaves the others as they are.

Use it to start, change or stop a schedule, to edit prompts, or to set an alert.

## Endpoint

```http
PATCH /v1/tests/{test_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
tests:write
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `test_id` | string | Saved test UUID. |

## Request body

Send at least one field of [Create test](create.md#request-body). The same
limits apply. These rules are special to changes:

- `test_type` cannot change. Create a new test instead.
- `"schedule": "off"` or `"schedule": null` stops the schedule. The test and its
  runs stay.
- `prompts`, `platforms`, `models`, `competitors` and `tags` replace the old
  value completely. To add one prompt, send the whole new list. `[]` clears
  `competitors` and `tags`, and `{}` clears `models`. `prompts` and `platforms`
  cannot be empty.
- When you remove a platform that `models` names, send the new `models` in the
  same request.
- `"alert_threshold": 0` or `"alert_threshold": null` removes the alert.
- A test that gets a schedule and has no `alert_threshold` also gets the default
  one: 20 for `ai_citations`, 55 for `content_intelligence`. Send
  `"alert_threshold": 0` in the same request for no alert.

## Example request

Run the test every day, and send an alert when the mention rate falls by 10
points or more:

```bash
curl -s -X PATCH "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"schedule": "daily", "alert_threshold": 10}'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.patch(
    f"{API}/v1/tests/11111111-1111-1111-1111-111111111111",
    headers=HEADERS,
    json={"schedule": "daily", "alert_threshold": 10},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(
  `${API}/v1/tests/11111111-1111-1111-1111-111111111111`,
  {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ schedule: "daily", alert_threshold: 10 }),
  },
);
const data = await resp.json();
console.log(data);
```

## Response

Status `200 OK` with the whole test, in the shape
[Get test](get.md#response) shows:

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "daily",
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
    "alert_threshold": 10,
    "notify": true,
    "created_at": "2026-12-21T09:00:00+00:00",
    "updated_at": "2026-12-22T14:30:00+00:00",
    "ai_platforms": "openai,perplexity"
  }
}
```

A changed schedule counts from the last run: a `daily` test is due one day after
`last_run`, and a `weekly` test after seven days.

## Errors

| Status | Meaning |
|---|---|
| `400` | `invalid_saved_test`: a value is not accepted. `field` names the field and `message` says why. |
| `400` | `nothing_to_change`: the request names no field. |
| `400` | `platform_not_configured`: the engine has no provider key for a platform you named. |
| `400` | The URL is not the address of a public page. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:write`. |
| `404` | Test was not found or does not belong to the authenticated account. |
| `422` | A field name is unknown or a value has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
