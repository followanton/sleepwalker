---
title: Pagination
description: Page-size limits and cursor pagination for Sleepwalker list and activity endpoints.
---

List and activity endpoints return the newest items first. Each endpoint has
its own page size settings.

| Endpoint | Parameter | Default | Range | Cursor pagination |
|---|---|---:|---:|---|
| `GET /v1/tests` | `limit` | 50 | 1 to 100 | Yes |
| `GET /v1/tests/{test_id}/runs` | `limit` | 10 | 1 to 20 | Yes |
| `GET /v1/visibility/runs` | `limit` | 20 | 1 to 100 | Yes |
| `GET /v1/content-intelligence/runs` | `limit` | 20 | 1 to 100 | Yes |
| `GET /v1/reports/by-url` | `limit` | 5 | 1 to 20 | No. Limits recent runs per matched test. |
| `GET /v1/activity` | `limit` | 20 | 1 to 100 | No |
| `GET /v1/usage` | `recent_limit` | 20 | 1 to 100 | No |

A number outside the range is set to the nearest allowed one.

## Request parameters

| Parameter | Type | Description |
|---|---|---|
| `limit` | integer | Number of items on the page. |
| `starting_after` | string | `next_starting_after` of the previous page. |

## Response fields

Lists with cursor pagination return:

| Field | Meaning |
|---|---|
| `has_more` | `true` when another page is available. |
| `next_starting_after` | ID to send as `starting_after` for the next page. `null` when there is no next page. |

## Example

First page:

```bash
curl -s "http://localhost:8000/v1/visibility/runs?limit=20" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

Next page:

```bash
curl -s "http://localhost:8000/v1/visibility/runs?limit=20&starting_after=22222222-2222-2222-2222-222222222222" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

This Python script reads all pages of saved tests:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

params = {"limit": 100}
while True:
    resp = requests.get(f"{API}/v1/tests", headers=HEADERS, params=params)
    resp.raise_for_status()
    page = resp.json()
    for test in page["tests"]:
        print(test["id"], test["name"])
    if not page["has_more"]:
        break
    params["starting_after"] = page["next_starting_after"]
```

If `starting_after` does not match an entry of the account, the API returns
`400` with `detail.error = "invalid_cursor"`.
