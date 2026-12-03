---
title: Serialize content
description: Extract a URL into Sleepwalker's normalized page content for agents, integrations, and downstream workflows.
---

Extracts one URL into Sleepwalker's normalized page content view.

Use this when an agent or integration needs the cleaned page content only, not prompt suggestions, trend discovery, scoring, or a saved run.

## Endpoint

```http
POST /v1/pages/content/serialize
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |
| `Content-Type` | Yes | `application/json` |

Required scope:

```text
pages:content:serialize
```

## Request body

| Field | Type | Required | Description |
|---|---|---:|---|
| `url` | string | Yes | Page URL to serialize. |
| `extraction_mode` | string | No | Accepts `ssr`, `csr`, or `full`. The current one-off endpoint always executes static SSR extraction; the other values remain accepted for compatibility. Defaults to `ssr`. |
| `max_chars` | integer | No | Maximum returned content characters. 1 to 25,000. Defaults to 12,000. |
| `offset` | integer | No | Character offset for paginating long content. Defaults to 0. |

## Example request

```bash
curl -s http://localhost:8000/v1/pages/content/serialize \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "max_chars": 12000,
    "offset": 0
  }'
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/pages/content/serialize",
    headers=HEADERS,
    json={
        "url": "https://www.example.com",
        "max_chars": 12000,
        "offset": 0,
    },
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/pages/content/serialize`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
    max_chars: 12000,
    offset: 0,
  }),
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "serialization": {
    "url": "https://www.example.com",
    "http_status": 200,
    "content_view": "## Page: Acme Outdoor | Hiking and camping gear\nURL: https://www.example.com\nDescription: ...",
    "content_view_offset": 0,
    "content_view_chars": 9000,
    "content_view_truncated": false,
    "next_offset": null,
    "billing": {
      "billable": true,
      "credit_action": "pages.content.serialize",
      "estimated_credits": "1.00",
      "credits_enforced": true,
      "reason": "content_serialization_completed",
      "status": "settled",
      "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000011",
      "reserved_credits": "1.00",
      "settled_credits": "1.00",
      "released_credits": "0.00"
    },
    "payload_limits": {
      "raw_extraction_returned": false,
      "max_chars": 12000
    }
  }
}
```

## Response fields

| Field | Type | Description |
|---|---|---|
| `serialization.content_view` | string | Normalized text representation of title, metadata, headings, body copy, and relevant page sections. |
| `serialization.content_view_truncated` | boolean | Whether more content is available beyond `max_chars`. |
| `serialization.next_offset` | integer or null | Use this value as `offset` to fetch the next slice. |
| `serialization.billing` | object | Whether the response is billable, its credit cost and, when credit enforcement is on, the reservation status. |

## Pagination example

If `content_view_truncated` is `true`, request the next slice:

```bash
curl -s http://localhost:8000/v1/pages/content/serialize \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.example.com",
    "max_chars": 12000,
    "offset": 12000
  }'
```

## Credits

A successful page serialization costs 1 credit. Failed validation, blocked
pages and unsupported pages return `billing.billable: false` and cost nothing.

The engine reserves the credits before it fetches the page, returns `402`
when the balance is too low, and settles or releases the reservation when the
work ends. An instance with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false`
skips the balance check and only reports the estimate, with
`credits_enforced: false`. See
[Credits](../../self-hosting/credits.md#enforcement).

## Errors

| Status | Meaning |
|---|---|
| `400` | Invalid URL or unsupported `extraction_mode`. |
| `401` | Missing or invalid API key. |
| `402` | Insufficient credits. |
| `403` | API key is missing `pages:content:serialize`. |
| `422` | `url` is missing, or `max_chars`/`offset` has the wrong type or falls outside its declared bound. |
| `503` | Credit storage is temporarily unavailable. Try again shortly. |

Extraction failures and API-key rate limits are documented in [Errors](../../reference/errors.md).
