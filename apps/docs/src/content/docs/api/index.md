---
title: API
description: Sleepwalker API base URL, authentication, endpoints, statuses, credits and limits.
---

The Sleepwalker API lets you run AI Visibility and Content Intelligence
workflows over HTTP from your own systems.

Use it to serialize pages, generate visibility prompts, queue AI Visibility
runs, score content, create saved Content Intelligence runs and read results.

## Base URL

The engine serves the API. On a local instance:

```text
http://localhost:8000
```

On a server, use the HTTPS address of your engine. The console's **API**
screen shows the base URL your instance uses. The CLI and the scripts in
`examples/` read it from `SLEEPWALKER_API_BASE_URL`:

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
```

The examples in this reference call `http://localhost:8000` directly. Replace
it with your own address.

## Create an API key

1. Sign in to the console.
2. Open **API**.
3. Enter a clear key name.
4. Keep **Allow actions** on if the key should start runs. Turn it off for a
   read-only key.
5. Select **Generate** and copy the key right away.

The console shows the raw key once. Store it in an environment variable or a
secret manager, never in source code. API keys start with `sw_api_live_`.

API keys are for HTTP API requests. MCP tokens start with `sw_mcp_live_` and
are for MCP clients.

## Authenticate requests

Send the key as a bearer token:

```http
Authorization: Bearer $SLEEPWALKER_API_KEY
```

Example:

```bash
export SLEEPWALKER_API_KEY=sw_api_live_...   # your key

curl -s "http://localhost:8000/v1/tests?limit=20" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

## Scopes

New API keys cover the whole API by default: read access, page serialization,
prompt suggestions, AI Visibility runs and Content Intelligence actions. Turn
off **Allow actions** when a key should only read reports. The engine checks
the exact scope of every request, so a read-only key stays read-only.

| Scope | Allows |
|---|---|
| `tests:read` | List and inspect saved tests. |
| `runs:read` | Read the account's run summaries, statuses, usage and activity. |
| `pages:content:serialize` | Serialize page content. |
| `visibility:prompts:suggest` | Generate AI Visibility prompt ideas. |
| `visibility:runs:create` | Queue and cancel AI Visibility runs. |
| `content_intelligence:trends:discover` | Discover content trends. |
| `content_intelligence:content:score` | Score content without saving a run. |
| `content_intelligence:runs:create` | Queue saved Content Intelligence runs. |

See [Scopes](../reference/scopes.md) for the complete list.

## Endpoint reference

Successful requests return `200 OK`.

### GET

| Endpoint | Purpose | Scope |
|---|---|---|
| [`GET /v1/tests`](tests/list.md) | List saved tests. | `tests:read` |
| [`GET /v1/tests/{test_id}`](tests/get.md) | Read one saved test. | `tests:read` |
| [`GET /v1/reports/by-url`](tests/reports-by-url.md) | Find saved reports by URL. | `runs:read` |
| [`GET /v1/usage`](usage/usage.md) | Read the credit balance and usage. | `runs:read` |
| [`GET /v1/activity`](usage/activity.md) | Read recent request activity. | `runs:read` |
| [`GET /v1/visibility/models`](visibility/list-models.md) | List selectable models and their prices per probe. | `runs:read` |
| [`GET /v1/visibility/runs`](visibility/list-runs.md) | List direct AI Visibility runs. | `runs:read` |
| [`GET /v1/visibility/runs/{run_id}`](visibility/get-run.md) | Read one AI Visibility run. | `runs:read` |
| [`GET /v1/content-intelligence/runs`](content-intelligence/list-runs.md) | List direct Content Intelligence runs. | `runs:read` |
| [`GET /v1/content-intelligence/runs/{run_id}`](content-intelligence/get-run.md) | Read one Content Intelligence run. | `runs:read` |

### POST

| Endpoint | Purpose | Scope |
|---|---|---|
| [`POST /v1/pages/content/serialize`](pages/serialize.md) | Serialize page content. | `pages:content:serialize` |
| [`POST /v1/visibility/prompts/suggest`](visibility/suggest-prompts.md) | Generate AI Visibility prompt ideas. | `visibility:prompts:suggest` |
| [`POST /v1/visibility/runs`](visibility/create-run.md) | Queue an AI Visibility run. | `visibility:runs:create` |
| [`POST /v1/visibility/runs/{run_id}/cancel`](visibility/cancel-run.md) | Cancel a run's queued probes and release their credits. | `visibility:runs:create` |
| [`POST /v1/content-intelligence/trends/discover`](content-intelligence/discover-trends.md) | Discover content trends. | `content_intelligence:trends:discover` |
| [`POST /v1/content-intelligence/content/score`](content-intelligence/score-content.md) | Score content without saving a run. | `content_intelligence:content:score` |
| [`POST /v1/content-intelligence/runs`](content-intelligence/create-run.md) | Queue a saved Content Intelligence run. | `content_intelligence:runs:create` |

With `ENABLE_API_DOCS=true`, the engine also serves its generated OpenAPI
description at `/openapi.json` and interactive docs at `/docs`.

## Actions and runs

Sleepwalker separates single actions from saved runs.

| Type | What it does | Saved? |
|---|---|---|
| Serialization | Extracts normalized page content. | No |
| Prompt suggestion | Generates AI Visibility prompt ideas. | No |
| Trend discovery | Finds relevant content trends for a URL. | No |
| Content score | Scores a URL and returns recommendations. | No |
| AI Visibility run | Queues one or more prompt and platform probes. | Yes |
| Content Intelligence run | Queues a Content Intelligence analysis. | Yes |

Use saved runs when you need status polling, Activity and console visibility,
or results you can read later. Use single actions when you only need an
immediate result, such as a serialized page, prompt suggestions, trends or a
score.

## Statuses

Run endpoints return the statuses listed in [Enums](../reference/enums.md).

| Status | Meaning |
|---|---|
| `queued` | The run was accepted and waits to start. |
| `running` | Work has started. |
| `completed` | Work finished and results are available. |
| `failed`, `cancelled` | Work could not complete. Check the response for details. |

Create responses can also return `partially_queued` when some requested probes
were queued and the rest were skipped.

AI Visibility runs also report the mention rate, an `overall_score` equal to
that mention rate, an AI Visibility band, and probe counts for queued, running,
succeeded, errored and cancelled probes.

## Polling, not webhooks

Saved runs are asynchronous. Create a run, then poll its status endpoint until
it reaches a terminal state such as `completed`, `failed` or `cancelled`.
Sleepwalker does not send webhooks or callbacks.

Poll every 10 to 30 seconds. The worker picks up queued work within about 30
seconds by default.

## Credits

Credits meter usage on your instance. They are not money.

| Action | Credits |
|---|---:|
| 1 AI Visibility probe | per model, see [List visibility models](visibility/list-models.md) |
| Page content serialization | 1 |
| Prompt suggestion batch | 1 |
| Trend discovery | 1 |
| Content score with supplied trends | 2 |
| Content score without supplied trends | 3 |
| Saved Content Intelligence run, `score` depth | 3 |
| Saved Content Intelligence run, `full` depth | 6 |

Read endpoints, status polling and requests rejected before work starts do not
use credits. Visibility probes that fail without a usable response or citations
release their reserved credits. See [Credits](../self-hosting/credits.md) for
the default grant, enforcement and the credit lifecycle.

## Limits

| Area | Limit |
|---|---|
| Saved tests | `limit` defaults to 50 and is clamped to 1 to 50. |
| Reports by URL | `limit` defaults to 5 and is clamped to 1 to 20 recent runs per matched test. |
| Direct run lists and Activity | `limit` defaults to 20 and is clamped to 1 to 100. |
| Usage | `recent_limit` defaults to 20 and is clamped to 1 to 100. |
| Page serialization | `max_chars` must be between 1 and 25,000. Use `offset` to page through long content. |
| Prompt text | Visibility prompts can be up to 500 characters. |
| Request bodies | Up to 2 MiB by default (`MAX_REQUEST_BODY_BYTES`). |
| Result payloads | Result endpoints return compact data by default. Use include flags for heavier results. |

See [Limits](../reference/limits.md) for the complete table.

## Pagination

Run list endpoints return the newest items first and support cursor
pagination:

```text
GET /v1/visibility/runs?limit=20&starting_after=<run_id>
```

Responses include `has_more` and `next_starting_after`. See
[Pagination](../reference/pagination.md).

## Idempotency

Create run endpoints accept an `idempotency_key`. Use one when your
integration may retry a request after a timeout.

If the same account, source and key arrive again while the original run
exists, Sleepwalker returns `200 OK` with the existing run instead of creating
duplicate work. The key is scoped to the account and the access source.

```json
{
  "idempotency_key": "acme-homepage-1"
}
```

## Common errors

Error responses use a `detail` field. See [Errors](../reference/errors.md) for
response shapes and machine-readable values.

Endpoint pages list their own expected errors. Any API key request can also
return the shared authentication, rate limit, validation and availability
errors below.

| Status | Meaning |
|---|---|
| `400` | The request passed schema validation but has an invalid URL, cursor, filter or field combination. |
| `401` | Missing or invalid authentication. |
| `402` | Insufficient credits for an action that checks the balance. |
| `403` | The key lacks the required scope, the account is suspended or the action is turned off. |
| `404` | The resource does not exist or belongs to another account. |
| `413` | The request body is larger than `MAX_REQUEST_BODY_BYTES`. |
| `422` | A required body or query field is missing, has the wrong type or breaks a declared bound. |
| `429` | The API key's rate limit was exceeded. |
| `500` | Extraction, a provider call or another server operation failed. |
| `503` | The action is temporarily unavailable. |

## Versioning and stability

The API is versioned under `/v1`.

- Changes that break clients come with a new version path.
- Additive changes, such as new endpoints or new response fields, can appear
  within `/v1`.

Build clients that ignore unknown response fields instead of failing on them.
