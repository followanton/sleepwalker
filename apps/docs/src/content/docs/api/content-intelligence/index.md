---
title: Content Intelligence API
description: Discover trends, score pages, and queue Content Intelligence runs.
---

Content Intelligence endpoints analyze a page at once or queue a stored run. To repeat a run every day or every week, use the [saved tests API](../tests/index.md).

| Endpoint | Page |
|---|---|
| `POST /v1/content-intelligence/trends/discover` | [Discover trends](discover-trends.md) |
| `POST /v1/content-intelligence/content/score` | [Score content](score-content.md) |
| `POST /v1/content-intelligence/runs` | [Create content run](create-run.md) |
| `GET /v1/content-intelligence/runs` | [List content runs](list-runs.md) |
| `GET /v1/content-intelligence/runs/{run_id}` | [Get content run](get-run.md) |
