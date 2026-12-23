---
title: Serialize content
description: Extract a URL into Sleepwalker's normalized page content for agents, integrations, and downstream workflows.
---

Reads one page and returns its content as normalized text.

Use this when an agent or a script needs only the content of a page, without prompts, trends or a score.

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
| `extraction_mode` | string | No | You can leave this out. `ssr`, `csr` and `full` are accepted, but Sleepwalker always reads the HTML that the server sends and does not run JavaScript. |
| `max_chars` | integer | No | Maximum returned content characters. 1 to 25,000. Defaults to 12,000. |
| `offset` | integer | No | Character to start from, to read long content in parts. Defaults to 0. |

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
    "extraction_mode": "ssr",
    "engine_mode": "ssr_only",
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
| `serialization.content_view` | string | The content as Markdown: title, description, headings, body text, link texts and image descriptions. See [Page serialization](../../workflows/serialization.md#what-it-extracts). |
| `serialization.content_view_chars` | integer | Length of the whole content, not only of this part. |
| `serialization.content_view_truncated` | boolean | Whether there is more content after this part. |
| `serialization.next_offset` | integer or null | Send this value as `offset` to read the next part. |
| `serialization.billing` | object | Whether the response is billable, its credit cost and, when credit enforcement is on, the reservation status. |

## Read long content in parts

If `content_view_truncated` is `true`, request the next part. Every part is a
request of its own and costs 1 credit:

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

A successful page serialization costs 1 credit. If the page is blocked or has
no readable content, the response has `billing.billable: false` and costs
nothing. See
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
| `400` | Invalid URL or unsupported `extraction_mode`. |
| `401` | Missing or invalid API key. |
| `402` | `insufficient_credits`: the balance does not cover the action. |
| `403` | API key is missing `pages:content:serialize`, or page actions are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `422` | `url` is missing, or `max_chars` or `offset` has the wrong type or is out of range. |
| `429` | `too_many_active_actions`: the account already has three page actions in progress. |

Page failures, API-key rate limits and temporary server errors are documented in [Errors](../../reference/errors.md).
