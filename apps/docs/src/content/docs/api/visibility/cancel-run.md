---
title: Cancel visibility run
description: Cancel the queued remainder of a direct AI Visibility run and release credits reserved for unstarted probes.
---

Cancels the queued remainder of an AI Visibility run.

Use it to stop a run that turned out bigger or more expensive than intended. Probes no worker has picked up yet never run, and their reserved credits are released back to your account. Probes a worker has already claimed (workers take probes in small batches) finish and settle normally, and completed results stay available.

This endpoint works for runs created with [Create visibility run](create-run.md), the CLI or an MCP client. Runs of saved tests cannot be cancelled.

## Endpoint

```http
POST /v1/visibility/runs/{run_id}/cancel
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
visibility:runs:create
```

The same scope that can queue a run can stop one. Read-only keys cannot cancel.

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `run_id` | string | Direct AI Visibility run UUID. |

## Example request

```bash
curl -s -X POST http://localhost:8000/v1/visibility/runs/22222222-2222-2222-2222-222222222222/cancel \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

run_id = "22222222-2222-2222-2222-222222222222"
resp = requests.post(f"{API}/v1/visibility/runs/{run_id}/cancel", headers=HEADERS)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const runId = "22222222-2222-2222-2222-222222222222";
const resp = await fetch(`${API}/v1/visibility/runs/${runId}/cancel`, {
  method: "POST",
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "run_id": "22222222-2222-2222-2222-222222222222",
  "status": "partially_completed",
  "already_terminal": false,
  "cancelled_now": 31,
  "queued_probe_count": 0,
  "running_probe_count": 0,
  "succeeded_probe_count": 19,
  "errored_probe_count": 0,
  "cancelled_probe_count": 31,
  "settled_credits": "19.00",
  "released_credits": "31.00",
  "billing_pending": false
}
```

| Field | Meaning |
|---|---|
| `cancelled_now` | Probes this call stopped before they ran. |
| `released_credits` | Credits returned to your balance by this call. |
| `billing_pending` | `true` while probes are still executing. Their outcome settles when they finish, and the remaining release normally happens on the last completion. Poll [Get visibility run](get-run.md) until the run is terminal; the released amount equals `reserved_credits` minus `settled_credits`. |
| `settled_credits` | Credits the finished probes used. |
| `already_terminal` | `true` when the run had already finished; nothing changed. |

## Semantics

- Cancelling is idempotent. Repeating the call, or cancelling a finished run, changes nothing and reports the current state.
- Probes a worker is actively executing are not interrupted. They finish, settle for their own price, and stay in your results. Runs with in-flight probes report `billing_pending: true`; how long the drain takes depends on how many probes the worker had already claimed and how slow the selected model is.
- The remaining release normally happens automatically when the last in-flight probe finishes. If a worker crashes mid-probe, the run can instead sit in `running` without progressing; calling cancel again forces the stranded remainder out and releases its credits. Repeat cancels are always safe.
- The run ends as `cancelled` when no probe ran, as `partially_completed` when some probes succeeded and as `failed` when every probe that ran failed. [Get visibility run](get-run.md) with `include_results=true` returns the answers that finished before.
- Reserved credits for cancelled probes always return to your balance. Settled credits for completed probes are not refunded.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `visibility:runs:create`, or AI Visibility endpoints are turned off (`ENABLE_VISIBILITY_ACTION_ENDPOINTS=false`). |
| `404` | The run does not exist or belongs to another account. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
