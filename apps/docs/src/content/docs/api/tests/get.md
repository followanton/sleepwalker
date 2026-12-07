---
title: Get test
description: Read a saved AI Visibility or Content Intelligence test by ID, including its current configuration.
---

Returns one saved AI Visibility or Content Intelligence test owned by the authenticated user.

Use this when an integration already has a `test_id` and needs the current saved configuration before reading reports or queueing related actions.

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
curl -s "http://localhost:8000/v1/tests/11111111-0000-0000-0000-000000000000" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/tests/11111111-0000-0000-0000-000000000000",
    headers=HEADERS,
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(
  `${API}/v1/tests/11111111-0000-0000-0000-000000000000`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "test": {
    "id": "11111111-...",
    "name": "Homepage",
    "brand_name": "Acme Outdoor",
    "test_type": "ai_citations",
    "url": "https://www.example.com",
    "created_at": "2026-06-01T10:00:00Z",
    "updated_at": "2026-06-04T09:00:00Z"
  },
  "excluded_test_types": ["technical_monitoring"]
}
```

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:read`, or the test type is not exposed. |
| `404` | Test was not found or does not belong to the authenticated user. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
