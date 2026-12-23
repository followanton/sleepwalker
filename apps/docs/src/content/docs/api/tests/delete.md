---
title: Delete test
description: Delete a saved test together with its runs and results.
---

Deletes a saved test with all its runs and results. You cannot undo this.

To keep the results and only stop the schedule, send `"schedule": "off"` with
[Change test](update.md) instead.

## Endpoint

```http
DELETE /v1/tests/{test_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
tests:write
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `test_id` | string | Saved test UUID. |

## Example request

```bash
curl -s -X DELETE "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.delete(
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
  {
    method: "DELETE",
    headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
  },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "deleted": true,
  "test_id": "11111111-1111-1111-1111-111111111111"
}
```

Runs of this test that still wait in the queue are deleted too, and their
reserved credits are released. While a run is in progress, the test cannot be
deleted.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `tests:write`. |
| `404` | Test was not found or does not belong to the authenticated account. |
| `409` | `test_running`: a run of the test is in progress. Wait until it has finished, then delete the test. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
