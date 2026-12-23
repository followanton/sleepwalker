---
title: AI Visibility API
description: Create and read AI Visibility runs through the Sleepwalker API.
---

AI Visibility endpoints queue runs of prompts on AI platforms and read their status and results. To repeat a run every day or every week, use the [saved tests API](../tests/index.md).

| Endpoint | Page |
|---|---|
| `POST /v1/visibility/prompts/suggest` | [Suggest prompts](suggest-prompts.md) |
| `POST /v1/visibility/runs` | [Create visibility run](create-run.md) |
| `POST /v1/visibility/runs/{run_id}/cancel` | [Cancel visibility run](cancel-run.md) |
| `GET /v1/visibility/models` | [List visibility models](list-models.md) |
| `GET /v1/visibility/runs` | [List visibility runs](list-runs.md) |
| `GET /v1/visibility/runs/{run_id}` | [Get visibility run](get-run.md) |
