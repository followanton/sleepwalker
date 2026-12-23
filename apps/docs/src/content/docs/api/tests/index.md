---
title: Saved tests API
description: Create, read, change, run and delete saved tests through the Sleepwalker API.
---

A saved test keeps the settings of one AI Visibility or Content Intelligence
check. It runs when you ask for it and, with a schedule, every day or every
week.

| Endpoint | Page |
|---|---|
| `GET /v1/tests` | [List tests](list.md) |
| `GET /v1/tests/{test_id}` | [Get test](get.md) |
| `POST /v1/tests` | [Create test](create.md) |
| `PATCH /v1/tests/{test_id}` | [Change test](update.md) |
| `DELETE /v1/tests/{test_id}` | [Delete test](delete.md) |
| `POST /v1/tests/{test_id}/run` | [Run test](run.md) |
| `GET /v1/tests/{test_id}/runs` | [Read results](runs.md) |
| `GET /v1/tests/{test_id}/runs/{run_id}` | [Read results](runs.md) |
| `GET /v1/reports/by-url` | [Reports by URL](reports-by-url.md) |

[Saved tests](../../workflows/saved-tests.md) shows the whole workflow with MCP,
the CLI and the API, including schedules and email alerts.
