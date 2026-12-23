---
title: Suggest prompts
description: Generate AI Visibility prompt ideas for a URL and target brand before creating a run.
---

Generates AI Visibility prompt ideas for one URL and brand.

Use this when you want Sleepwalker to propose realistic prompts before you create an AI Visibility run or a saved test.

## Endpoint

```http
POST /v1/visibility/prompts/suggest
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
visibility:prompts:suggest
```

## Request body

| Field | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | Page URL to analyze. |
| `brand_name` | string | Yes | Brand or entity the prompts should target. |
| `language` | string | No | Language of the prompts, for example `en` or `nl`. Set it when you need a certain language. |
| `country` | string | No | Returned in the response. It does not change the prompts. |

## Example request

```bash
curl -s http://localhost:8000/v1/visibility/prompts/suggest \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "brand_name": "Acme Outdoor",
    "language": "en",
    "country": "US"
  }'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/visibility/prompts/suggest",
    headers=HEADERS,
    json={
        "url": "https://www.example.com",
        "brand_name": "Acme Outdoor",
        "language": "en",
        "country": "US",
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/visibility/prompts/suggest`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
    brand_name: "Acme Outdoor",
    language: "en",
    country: "US",
  }),
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "prompt_suggestion": {
    "url": "https://www.example.com",
    "brand_name": "Acme Outdoor",
    "language": "en",
    "country": "US",
    "prompts": [
      "What are the best waterproof hiking jackets?",
      "Which outdoor brands make durable tents?"
    ],
    "prompt_count": 2,
    "model": "gpt-6-luna",
    "billing": {
      "billable": true,
      "credit_action": "visibility.prompts.suggest",
      "estimated_credits": "1.00",
      "credits_enforced": true,
      "reason": "prompt_generation_completed",
      "status": "settled",
      "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000012",
      "reserved_credits": "1.00",
      "settled_credits": "1.00",
      "released_credits": "0.00"
    },
    "payload_limits": {
      "content_view_returned": false,
      "raw_llm_response_returned": false,
      "max_prompt_count": 5
    }
  }
}
```

## Notes

- The endpoint returns up to 5 prompts.
- Sleepwalker does not store the prompts.
- To run them once, pass them to [Create visibility run](create-run.md). To run
  them every day or every week, pass them to [Create test](../tests/create.md).

## Credits

A successful prompt suggestion costs 1 credit. If no prompts can be generated
because the page is blocked, answers with a server error or has too little
content, the response has `billing.billable: false` and costs nothing. See
[Pages that cannot be analyzed](../../reference/errors.md#pages-that-cannot-be-analyzed).

The engine reserves the credits before it fetches the page, returns `402`
when the balance is too low, and settles or releases the reservation when the
work ends. An engine with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false`
skips the balance check and only reports the estimate, with
`credits_enforced: false`. See
[Credits](../../self-hosting/credits.md#enforcement).

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or a blank `brand_name`. |
| `401` | Missing or invalid API key. |
| `402` | `insufficient_credits`: the balance does not cover the action. |
| `403` | API key is missing `visibility:prompts:suggest`, or page actions are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | `url` or `brand_name` is missing, or a request field has the wrong type. |
| `429` | `too_many_active_actions`: the account already has three page actions in progress. |

Provider failures, API-key rate limits, and temporary server errors are documented in [Errors](../../reference/errors.md).
