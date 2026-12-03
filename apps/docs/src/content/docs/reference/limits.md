---
title: Limits
description: Payload, batch, response size and rate limits of the Sleepwalker API and MCP server.
---

Sleepwalker keeps responses bounded so agents and API clients stay reliable.

## Payload budget

Some clients have practical response-size limits. Sleepwalker returns compact payloads by default.

Large artifacts are exposed through summaries and drilldowns:

- Run summaries return compact counts and IDs.
- Prompt responses are fetched one at a time.
- Page serialization returns bounded chunks.
- Status endpoints avoid embedding oversized result payloads.

## Batch runs

Run bulk AI Visibility work as one queued batch action, not hundreds of separate tool calls.

Good:

```text
Create one run with 100 prompts x 4 platforms.
```

Bad:

```text
Call the tool 400 times from an agent loop.
```

## Partial execution

If a user requests more probes than their current credits can fund, Sleepwalker can still run the funded probes and mark the rest as not run because of insufficient credits.

The response shows what ran, what did not run, and why.

## API limits

| Area | Limit |
|---|---:|
| Distinct visibility prompts per run | 100 |
| Distinct visibility platforms per run | 4 |
| Visibility probes per run | 400 |
| Visibility prompt length | 500 characters |
| Visibility competitors | 10 |
| Visibility and content run list page size | 100 |
| Activity page size | 100 |
| Saved test list page size | 50 |
| Reports by URL: recent runs per matched test | 20 |
| Usage telemetry rows | 100 |
| Page serialization `max_chars` | 25,000 |
| Prompt suggestions returned | 5 |
| Content trends returned | 5 |
| Content trend citations returned | 10 |
| Content score recommendations returned | 3 |
| Visibility results returned per paged status request | 400 |
| Request body size | 2 MiB (`MAX_REQUEST_BODY_BYTES`) |

## Saved tests

A saved AI Visibility test runs every prompt on every platform it lists, so it
has the same limits as a run created through the API. The database refuses a
saved test with too many or too long prompts or competitors, and the engine
checks every limit again before each run.

| Area | Limit |
|---|---:|
| Prompts per saved test | 100 |
| Prompt length | 500 characters |
| Platforms per saved test | 4 |
| Probes per run (prompts x platforms) | 400 |
| Competitors per saved test | 10 |
| Competitor name length | 200 characters |

A manual run of a saved test outside these limits fails with `400` and the
reason `saved_test_over_limits`. A scheduled run records a failed run that
names the limit. Neither uses credits or calls a provider.

## Rate limits

Each API key can make 300 authenticated requests per hour by default. Change
the limit with `API_KEY_RATE_LIMIT_PER_HOUR`. A key over the limit gets
`429 rate_limited`.

Each account can have 3 page actions (serialization, prompt suggestions, trend
discovery and content scoring) and 3 saved test runs in progress at the same
time, whether they come from the console, an API key or MCP. Another one gets
`429` with the reason `too_many_active_actions` or `too_many_active_runs`.
Change the limits with `MAX_ACTIVE_PAGE_ACTIONS_PER_USER` and
`MAX_ACTIVE_MANAGED_RUNS_PER_USER`.

Each page fetch has one time limit of 25 seconds for the connection,
redirects, headers and body together, and reads at most 8 MiB.

MCP tool calls have their own limits per user. See
[MCP limits](../mcp/reference/limits.md#rate-limits).
