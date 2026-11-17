---
title: Pagination
description: Page-size limits and cursor pagination for Sleepwalker list and activity endpoints.
---

List and activity endpoints return the newest items first. Each endpoint has
its own page size settings.

| Endpoint | Parameter | Default | Range | Cursor pagination |
|---|---|---:|---:|---|
| `GET /v1/visibility/runs` | `limit` | 20 | 1 to 100 | Yes |
| `GET /v1/content-intelligence/runs` | `limit` | 20 | 1 to 100 | Yes |
| `GET /v1/tests` | `limit` | 50 | 1 to 50 | No |
| `GET /v1/reports/by-url` | `limit` | 5 | 1 to 20 | No. Limits recent runs per matched test. |
| `GET /v1/activity` | `limit` | 20 | 1 to 100 | No |
| `GET /v1/usage` | `recent_limit` | 20 | 1 to 100 | No |

## Cursor fields

The two direct-run list responses include:

| Field | Meaning |
|---|---|
| `has_more` | `true` when another page is available. |
| `next_starting_after` | Run ID to pass as `starting_after` for the next page. `null` when there is no next page. |

## Request parameters

| Parameter | Type | Description |
|---|---|---|
| `limit` | integer | Page size. Defaults to `20` and is clamped to 1 to 100. |
| `starting_after` | string | Run ID from the previous page. |

## Example

First page:

```bash
curl -s "http://localhost:8000/v1/visibility/runs?limit=20" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

Next page:

```bash
curl -s "http://localhost:8000/v1/visibility/runs?limit=20&starting_after=6a75b22b-..." \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

If `starting_after` does not match a run visible to the authenticated account,
the API returns `400` with `detail.error = "invalid_cursor"`.
