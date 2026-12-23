---
title: API
description: Sleepwalker API base URL, authentication, endpoints, statuses, credits and limits.
---

The Sleepwalker API lets you run AI Visibility and Content Intelligence
workflows over HTTP from your own systems.

Use it to create saved tests that run every day or every week, queue AI
Visibility runs, score content, serialize pages and read results.

## Base URL

The engine serves the API. On your own computer:

```text
http://localhost:8000
```

On a server, use the HTTPS address of your engine. The CLI and the scripts in
`examples/` read the address from `SLEEPWALKER_API_BASE_URL`:

```bash
export SLEEPWALKER_API_BASE_URL=http://localhost:8000
```

The examples in this reference call `http://localhost:8000` directly. Replace
it with your own address.

Call the API from a server, a script or a command line. A web page can call it
from the browser only when the server owner allows the origin of the page in
[`ENGINE_CORS_ORIGINS`](../self-hosting/configuration.md).

## Create an API key

API keys start with `sw_api_live_`. The setup command of a new instance prints
the first one. To create another, run the admin command in the Sleepwalker
folder:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py keys create --name "Reports script"
```

The command prints the key once. Copy it right away, and keep it in an
environment variable or a secret manager, never in source code.

Add `--read-only` for a key that only reads, or `--scopes` for the exact
[scopes](#scopes). [Administration](../self-hosting/administration.md) explains
how to list and revoke keys.

API keys are for HTTP requests and the CLI. MCP clients use MCP tokens, which
start with `sw_mcp_live_`.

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

A new API key has every scope. `--read-only` gives it the first two. The engine
checks the scope of every request.

| Scope | Allows |
|---|---|
| `tests:read` | List and read saved tests. |
| `runs:read` | Read run summaries, statuses, results, usage and activity. |
| `tests:write` | Create, change and delete saved tests. |
| `tests:run` | Run a saved test now. |
| `pages:content:serialize` | Serialize page content. |
| `visibility:prompts:suggest` | Generate AI Visibility prompt ideas. |
| `visibility:runs:create` | Queue and cancel AI Visibility runs. |
| `content_intelligence:trends:discover` | Discover content trends. |
| `content_intelligence:content:score` | Score content without saving a run. |
| `content_intelligence:runs:create` | Queue Content Intelligence runs. |

See [Scopes](../reference/scopes.md) for the scopes of keys and MCP tokens.

## Endpoint reference

Successful requests return `200 OK`. Creating a saved test returns
`201 Created`.

### GET

| Endpoint | Purpose | Scope |
|---|---|---|
| [`GET /v1/tests`](tests/list.md) | List saved tests. | `tests:read` |
| [`GET /v1/tests/{test_id}`](tests/get.md) | Read one saved test. | `tests:read` |
| [`GET /v1/tests/{test_id}/runs`](tests/runs.md) | List the runs of a saved test. | `runs:read` |
| [`GET /v1/tests/{test_id}/runs/{run_id}`](tests/runs.md) | Read the complete result of one run. | `runs:read` |
| [`GET /v1/reports/by-url`](tests/reports-by-url.md) | Find results of saved tests by URL. | `runs:read` |
| [`GET /v1/usage`](usage/usage.md) | Read the credit balance and usage. | `runs:read` |
| [`GET /v1/activity`](usage/activity.md) | Read recent runs of every kind. | `runs:read` |
| [`GET /v1/visibility/models`](visibility/list-models.md) | List selectable models and their credits per probe. | `runs:read` |
| [`GET /v1/visibility/runs`](visibility/list-runs.md) | List direct AI Visibility runs. | `runs:read` |
| [`GET /v1/visibility/runs/{run_id}`](visibility/get-run.md) | Read one AI Visibility run. | `runs:read` |
| [`GET /v1/content-intelligence/runs`](content-intelligence/list-runs.md) | List direct Content Intelligence runs. | `runs:read` |
| [`GET /v1/content-intelligence/runs/{run_id}`](content-intelligence/get-run.md) | Read one Content Intelligence run. | `runs:read` |

### POST

| Endpoint | Purpose | Scope |
|---|---|---|
| [`POST /v1/tests`](tests/create.md) | Create a saved test. | `tests:write` |
| [`POST /v1/tests/{test_id}/run`](tests/run.md) | Run a saved test and wait for the result. | `tests:run` |
| [`POST /v1/pages/content/serialize`](pages/serialize.md) | Serialize page content. | `pages:content:serialize` |
| [`POST /v1/visibility/prompts/suggest`](visibility/suggest-prompts.md) | Generate AI Visibility prompt ideas. | `visibility:prompts:suggest` |
| [`POST /v1/visibility/runs`](visibility/create-run.md) | Queue an AI Visibility run. | `visibility:runs:create` |
| [`POST /v1/visibility/runs/{run_id}/cancel`](visibility/cancel-run.md) | Cancel a run's queued probes and release their credits. | `visibility:runs:create` |
| [`POST /v1/content-intelligence/trends/discover`](content-intelligence/discover-trends.md) | Discover content trends. | `content_intelligence:trends:discover` |
| [`POST /v1/content-intelligence/content/score`](content-intelligence/score-content.md) | Score content without saving a run. | `content_intelligence:content:score` |
| [`POST /v1/content-intelligence/runs`](content-intelligence/create-run.md) | Queue a Content Intelligence run. | `content_intelligence:runs:create` |

### PATCH and DELETE

| Endpoint | Purpose | Scope |
|---|---|---|
| [`PATCH /v1/tests/{test_id}`](tests/update.md) | Change a saved test or its schedule. | `tests:write` |
| [`DELETE /v1/tests/{test_id}`](tests/delete.md) | Delete a saved test with its runs. | `tests:write` |

`GET /health` needs no key and shows whether the engine is up. With
`ENABLE_API_DOCS=true`, the engine also serves its generated OpenAPI
description at `/openapi.json` and interactive docs at `/docs`.

## Actions, runs and saved tests

| Type | What it does | Stored? |
|---|---|---|
| Serialization | Extracts normalized page content. | No |
| Prompt suggestion | Generates AI Visibility prompt ideas. | No |
| Trend discovery | Finds relevant content trends for a URL. | No |
| Content score | Scores a URL and returns recommendations. | No |
| AI Visibility run | Queues one or more prompt and platform probes. | Yes |
| Content Intelligence run | Queues a Content Intelligence analysis. | Yes |
| Saved test | Keeps the settings of a check and runs it on request or on a schedule. | Yes |

Use a single action when you only need an immediate result. Use a run when you
want to poll for the result and read it again later. Use a saved test when you
want to repeat the same check and compare its results.

## Statuses

Direct runs return the statuses listed in [Enums](../reference/enums.md):

| Status | Meaning |
|---|---|
| `queued` | The run was accepted and waits to start. |
| `running` | Work has started. |
| `completed` | Work finished and results are available. |
| `partially_completed` | Some AI Visibility probes finished and others did not. |
| `failed`, `cancelled` | Work could not complete. Check the response for details. |

Create responses can also return `partially_queued` when some requested probes
were queued and the rest were skipped. Runs of saved tests have
[statuses of their own](../reference/enums.md#saved-test-statuses).

AI Visibility runs also report the mention rate, an `overall_score` equal to
that mention rate, an AI Visibility band, and probe counts for queued, running,
succeeded, errored and cancelled probes.

## Polling, not webhooks

Direct runs are asynchronous. Create a run, then poll its status endpoint until
it reaches a terminal state: `completed`, `partially_completed`, `failed` or
`cancelled`. Sleepwalker does not send webhooks or callbacks.

Poll every 10 to 30 seconds. The worker picks up queued work within about 30
seconds by default.

[Run test](tests/run.md) is different: it waits and returns the result in the
same response.

## Credits

Credits are the spending limit of an account. They are not money. A new account
starts with 1,000,000.

| Action | Credits |
|---|---:|
| One AI Visibility probe | per model, see [List visibility models](visibility/list-models.md) |
| Page content serialization | 1 |
| Prompt suggestion batch | 1 |
| Trend discovery | 1 |
| Content score with supplied trends | 2 |
| Content score without supplied trends | 3 |
| Content Intelligence run, `score` depth | 3 |
| Content Intelligence run, `full` depth | 6 |
| Saved AI Visibility test, one run | prompts times the credits of each platform's model |
| Saved Content Intelligence test, one run | 3 on a schedule, 6 when you run it |

Read endpoints, status polling, changes to saved tests and requests rejected
before work starts do not use credits. Work that the balance cannot cover is
refused with `402`. See [Credits](../self-hosting/credits.md) for the credit
lifecycle and for how to add credits.

## Limits

| Area | Limit |
|---|---|
| Saved tests | `limit` defaults to 50 and is clamped to 1 to 100. |
| Runs of a saved test | `limit` defaults to 10 and is clamped to 1 to 20. |
| Reports by URL | `limit` defaults to 5 and is clamped to 1 to 20 recent runs per matched test. |
| Direct run lists and Activity | `limit` defaults to 20 and is clamped to 1 to 100. |
| Usage | `recent_limit` defaults to 20 and is clamped to 1 to 100. |
| Page serialization | `max_chars` must be between 1 and 25,000. Use `offset` to page through long content. |
| Prompt text | Visibility prompts can be up to 500 characters. |
| Request bodies | Up to 2 MiB by default (`MAX_REQUEST_BODY_BYTES`). |
| Requests per API key | 300 per hour by default (`API_KEY_RATE_LIMIT_PER_HOUR`). |

See [Limits](../reference/limits.md) for the complete table.

## Pagination

The lists of saved tests, their runs and direct runs return the newest items
first and support cursor pagination:

```text
GET /v1/visibility/runs?limit=20&starting_after=<run_id>
```

Responses include `has_more` and `next_starting_after`. See
[Pagination](../reference/pagination.md).

## Idempotency

The two endpoints that create direct runs accept an `idempotency_key`. Use one
when your integration may retry a request after a timeout.

If the same account, source and key arrive again while the original run
exists, Sleepwalker returns `200 OK` with the existing run instead of creating
duplicate work. The key is scoped to the account, the access source and the
endpoint, so an AI Visibility run and a Content Intelligence run can share one.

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
| `400` | The request has the right shape, but a value is not accepted: a URL, a cursor, a filter or a combination of fields. |
| `401` | Missing or invalid API key. |
| `402` | The credit balance does not cover the action. |
| `403` | The key lacks the scope, has expired or was revoked, the account is suspended or the action is turned off. |
| `404` | The resource does not exist or belongs to another account. |
| `409` | The account already has the most saved tests it can have, or the saved test is running. |
| `413` | The request body is larger than `MAX_REQUEST_BODY_BYTES`. |
| `422` | A field is missing, has the wrong type or breaks a declared bound. Saved tests also refuse unknown field names. |
| `429` | The key reached its rate limit, or the account has too many actions in progress. |
| `500` | Extraction, a provider call or another server operation failed. |
| `503` | The database cannot be reached, or the action is temporarily unavailable. Try again. |

## Versioning and stability

The API is versioned under `/v1`.

- Changes that break clients come with a new version path.
- Additive changes, such as new endpoints or new response fields, can appear
  within `/v1`.

Build clients that ignore unknown response fields instead of failing on them.
