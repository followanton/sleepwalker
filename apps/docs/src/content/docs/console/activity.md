---
title: Activity
description: How the Sleepwalker console shows requests, sources, statuses and credit use.
---

**Activity logs** is the operational view of Sleepwalker usage. It is not a
second analytics dashboard: run analysis stays in **Console**.

## What Activity shows

- Requests over time.
- Credit usage over time.
- Recent requests.
- The source of each request: console, MCP, API, CLI or scheduled jobs.
- Status and credit state.

## Recent requests

Recent requests are compact operational events. Use them to check which
access path created an action and what it cost.

## Credit states

| State | Meaning |
|---|---|
| Estimated | Credit enforcement is off: Sleepwalker recorded the expected cost without reserving credits. |
| Reserved | Credits were held before the work started. |
| Settled | The action finished and its credits were used. |
| Released | Reserved credits were returned because the work did not complete or was cancelled. |
| Failed | The action failed after it was created. |

By default every action that uses credits reserves them before it starts. An
instance that turns credit enforcement off records some actions only as an
estimate. See [Credits](../self-hosting/credits.md#enforcement).

The same data is available through [`GET /v1/activity`](../api/usage/activity.md)
and [`GET /v1/usage`](../api/usage/usage.md).
