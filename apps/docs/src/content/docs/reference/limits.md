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

## Rate limits

Each API key can make 300 authenticated requests per hour by default. Change
the limit with `API_KEY_RATE_LIMIT_PER_HOUR`. A key over the limit gets
`429 rate_limited`.

MCP tool calls have their own limits per user. See
[MCP limits](../mcp/reference/limits.md#rate-limits).
