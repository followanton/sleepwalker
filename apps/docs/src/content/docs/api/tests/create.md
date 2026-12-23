---
title: Create test
description: Save an AI Visibility or Content Intelligence test that runs on request, every day or every week.
---

Creates a saved test. With a `schedule`, Sleepwalker runs it every day or every
week. Without one, it runs only when you [run it](run.md).

Creating a test uses no credits. Its runs do.

## Endpoint

```http
POST /v1/tests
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

## Request body

These fields apply to both types of test:

| Field | Type | Required | Description |
|---|---|---:|---|
| `name` | string | Yes | Name of the test, up to 200 characters. |
| `url` | string | Yes | Address of the public page to check, up to 2,048 characters. |
| `test_type` | string | Yes | `ai_citations` for AI Visibility or `content_intelligence`. It cannot change later. |
| `schedule` | string | No | `daily` or `weekly`. Leave it out, or send `off` or `null`, for no schedule. |
| `alert_threshold` | integer | No | When to send an alert email, 1 to 100. `0` or `null` means no alert. See [Alert threshold](#alert-threshold). |
| `notify` | boolean | No | `false` turns the alert emails of this test off. Defaults to `true`. |
| `tags` | array of strings | No | Up to 20 labels for your own use, each up to 40 characters. |
| `language` | string | No | Language code such as `en` or `pt-BR`. Defaults to `en`. |
| `country` | string | No | Two-letter country code. Defaults to `US`. |

These fields apply only to `ai_citations`. Leave them out for
`content_intelligence`:

| Field | Type | Required | Description |
|---|---|---:|---|
| `brand_name` | string | Yes | Brand to look for in the answers, up to 200 characters. |
| `prompts` | array of strings | Yes | 1 to 100 questions, each up to 500 characters. Duplicates are removed. |
| `platforms` | array of strings | No | Any of `openai`, `perplexity`, `grok` and `gemini`. Defaults to every platform with a provider key. |
| `models` | object | No | A model for each platform, for example `{"openai": "latest"}`. Defaults to the default model of each platform. |
| `competitors` | array of strings | No | Up to 10 competitor names, each up to 200 characters. |

The number of prompts times the number of platforms can be at most 400.

A value in `models` is a model ID or one of the roles `default`, `latest` and
`prior`. A role is looked up again before every run, so the test moves to a new
model when the role does. [List visibility models](../visibility/list-models.md)
shows the IDs, the roles and their prices.

An unknown field name returns `422`, so a typing mistake is not ignored.

### Alert threshold

The meaning of `alert_threshold` depends on the type of test:

| `test_type` | Sends an alert when | Default with a schedule |
|---|---|---:|
| `ai_citations` | The mention rate fell by at least this many percentage points since the previous run. | 20 |
| `content_intelligence` | The content score is below this number. | 55 |

Only scheduled runs send alerts, and the first run of a test never does.
[Saved tests](../../workflows/saved-tests.md#get-alerts-by-email) explains the
email settings.

## Example request

```bash
curl -s -X POST "http://localhost:8000/v1/tests" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "brand_name": "Acme Outdoor",
    "prompts": [
      "What are the best waterproof hiking jackets?",
      "Which brands make durable hiking jackets?"
    ],
    "platforms": ["openai", "perplexity"],
    "competitors": ["Northwind Outfitters"]
  }'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/tests",
    headers=HEADERS,
    json={
        "name": "Hiking jackets",
        "url": "https://www.example.com/jackets",
        "test_type": "ai_citations",
        "schedule": "weekly",
        "brand_name": "Acme Outdoor",
        "prompts": [
            "What are the best waterproof hiking jackets?",
            "Which brands make durable hiking jackets?",
        ],
        "platforms": ["openai", "perplexity"],
        "competitors": ["Northwind Outfitters"],
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/tests`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    name: "Hiking jackets",
    url: "https://www.example.com/jackets",
    test_type: "ai_citations",
    schedule: "weekly",
    brand_name: "Acme Outdoor",
    prompts: [
      "What are the best waterproof hiking jackets?",
      "Which brands make durable hiking jackets?",
    ],
    platforms: ["openai", "perplexity"],
    competitors: ["Northwind Outfitters"],
  }),
});
const data = await resp.json();
console.log(data);
```

## Response

Status `201 Created`:

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "status": "idle",
    "last_run": null,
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
    "updated_at": "2026-12-21T09:00:00+00:00",
    "ai_platforms": "openai,perplexity"
  }
}
```

[Get test](get.md#response-fields) describes every field. The first scheduled
run starts within about 10 minutes.

## Errors

| Status | Meaning |
|---|---|
| `400` | `invalid_saved_test`: a value is not accepted. `field` names the field and `message` says why. |
| `400` | `platform_not_configured`: the engine has no provider key for a platform you named. |
| `400` | The URL is not the address of a public page. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:write`. |
| `409` | `saved_test_limit`: the account already has the most saved tests it can have, 100 by default. |
| `422` | A required field is missing, a field name is unknown or a value has the wrong type. |

A refused value looks like this:

```json
{
  "detail": {
    "message": "schedule can be daily, weekly or off",
    "reason": "invalid_saved_test",
    "field": "schedule"
  }
}
```

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
