---
title: Usage
description: Read the credit balance, credit grants, daily usage and recent usage events of the authenticated account.
---

Returns the credit balance, active credit grants, daily usage and recent usage
events of the authenticated account.

Use it to show the balance and recent credit activity in your own reports. The
CLI's `sleepwalker credits` and `sleepwalker usage` commands call it.

## Endpoint

```http
GET /v1/usage
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
runs:read
```

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `recent_limit` | integer | No | Number of recent ledger rows and usage events to return. Clamped between 1 and 100. Defaults to 20. |

## Example request

```bash
curl -s "http://localhost:8000/v1/usage?recent_limit=2" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/usage",
    headers=HEADERS,
    params={"recent_limit": 2},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/usage?recent_limit=2`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "profile": {
    "user_id": "44444444-4444-4444-4444-444444444444"
  },
  "credits": {
    "available_credit_units": "999993.00",
    "used_credit_units": "7.00",
    "active_grant_count": 1,
    "active_grants": [
      {
        "id": "5b1e2c3d-...",
        "source": "admin",
        "credit_units": "1000000.00",
        "remaining_credit_units": "999993.00",
        "expires_at": null,
        "created_at": "2026-12-21T09:00:00.214873+00:00"
      }
    ]
  },
  "usage_period": {
    "since": "2026-11-22T00:00:00+00:00",
    "timezone": "UTC",
    "daily_usage": [
      {
        "day": "2026-12-21",
        "source": "api",
        "action_count": 2,
        "settled_credit_units": 7.0,
        "pending_credit_units": 0
      }
    ]
  },
  "recent_credit_ledger": [
    {
      "id": "b6c7d8e9-...",
      "created_at": "2026-12-21T12:39:55.310492+00:00",
      "action_name": "content_intelligence.runs.create",
      "entry_type": "reservation",
      "credit_units": "-3.00",
      "status": "settled",
      "run_id": null,
      "reservation_id": "f0e1d2c3-..."
    },
    {
      "id": "c4f1a2b3-...",
      "created_at": "2026-12-21T12:30:00.204815+00:00",
      "action_name": "visibility.runs.create",
      "entry_type": "reservation",
      "credit_units": "-4.00",
      "status": "settled",
      "run_id": "22222222-2222-2222-2222-222222222222",
      "reservation_id": "d2e3f4a5-..."
    }
  ],
  "recent_usage_events": [
    {
      "id": "f7a8b9c0-...",
      "created_at": "2026-12-21T12:39:55.310492+00:00",
      "source": "api",
      "actor_type": "api_key",
      "action_name": "content_intelligence.runs.create",
      "resource_type": "content_run",
      "resource_id": "33333333-3333-3333-3333-333333333333",
      "event_type": "reservation",
      "raw_units": 1,
      "credit_units": "3.00",
      "settled_credit_units": "3.00",
      "provider": null,
      "platform": null,
      "model": null,
      "prompt_count": 0,
      "probe_count": 0,
      "status": "settled"
    },
    {
      "id": "a1b2c3d4-...",
      "created_at": "2026-12-21T12:30:00.204815+00:00",
      "source": "api",
      "actor_type": "api_key",
      "action_name": "visibility.runs.create",
      "resource_type": "visibility_run",
      "resource_id": "22222222-2222-2222-2222-222222222222",
      "event_type": "reservation",
      "raw_units": 4,
      "credit_units": "4.00",
      "settled_credit_units": "4.00",
      "provider": null,
      "platform": null,
      "model": null,
      "prompt_count": 2,
      "probe_count": 4,
      "status": "settled"
    }
  ],
  "billing_state": {
    "credit_metering": "usage_meter",
    "read_endpoint_metered": false,
    "notes": [
      "Credits meter usage, and work the balance cannot cover is refused.",
      "Read-only usage calls are not charged."
    ]
  }
}
```

In this example, an AI Visibility run with 4 probes used 4 credits and a
Content Intelligence run used 3. On an engine with
`ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT=false`, the Content Intelligence run
would have the event type `estimated` instead, and the balance would not
change. The first note in `billing_state.notes` describes the settings of your
engine.

## Response sections

| Section | Description |
|---|---|
| `profile` | The account's user ID. It does not include the email address. |
| `credits` | Available credits, settled usage and the active credit grants. |
| `usage_period` | Daily usage per source for the last 30 days, in UTC. |
| `recent_credit_ledger` | Recent changes to the balance: grants, reservations and their settlement or release. |
| `recent_usage_events` | Recent work with its status and `source`: `api` for API requests and the CLI, `mcp` for MCP clients and `scheduler` for scheduled tests. |
| `billing_state` | How this engine meters credits. Read endpoints are never metered. |

The credits an account starts with and the credits added with
`manage.py credits add` both have the source `admin`.

## Credit notes

- Read endpoints do not use credits.
- `used_credit_units` counts settled credits only. Estimated costs do not
  count.
- Usage events can be `estimated`, `reserved`, `settled`, `released` or
  `failed`.

See [Credits](../../self-hosting/credits.md#credit-lifecycle) for the
definitions and for how to add credits.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | The API key is missing `runs:read`. |
| `422` | `recent_limit` has the wrong type. |
| `503` | Usage or credit storage is temporarily unavailable. |

API key rate limits are documented in [Errors](../../reference/errors.md).
