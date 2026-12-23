---
title: Limits
description: Request, run, page and rate limits of the Sleepwalker API and MCP server.
---

These limits hold for the API, the MCP server and the CLI.

## Requests and answers

| Area | Limit |
|---|---:|
| Request body | 2 MiB (`MAX_REQUEST_BODY_BYTES`) |
| Page address | 2,048 characters |
| Entries per page: tests, visibility runs and content runs | 100 |
| Entries per page: runs of one saved test | 20 |
| Activity entries | 100 |
| Usage events and ledger entries | 100 |
| Reports by URL: recent runs per matched test | 20 |
| Page serialization: characters per answer (`max_chars`) | 25,000 |
| Prompt suggestions returned | 5 |
| Content trends returned | 5 |
| Content trend citations returned | 10 |
| Content score recommendations returned | 3 |

Longer results come in parts. Read lists with
[cursors](pagination.md) and serialized pages with `offset`.

## AI Visibility runs

| Area | Limit |
|---|---:|
| Prompts per run | 100 |
| Prompt length | 500 characters |
| Platforms per run | 4 |
| Probes per run (prompts x platforms) | 400 |
| Competitors | 10 |

Create one run for all your prompts instead of one request per prompt. A run
with 100 prompts on four platforms is one request.

If the credit balance covers only some of the probes, the run starts with those.
The answer says how many probes were skipped and why.

## Saved tests

A saved AI Visibility test runs every prompt on every platform it lists, so it
has the same limits as a run. The engine checks them when you save the test and
again before each run.

| Area | Limit |
|---|---:|
| Prompts per saved test | 100 |
| Prompt length | 500 characters |
| Platforms per saved test | 4 |
| Probes per run (prompts x platforms) | 400 |
| Competitors per saved test | 10 |
| Test name, brand name and competitor name | 200 characters |
| Tags per saved test | 20 |
| Tag length | 40 characters |
| Saved tests per account | 100 |

A saved test outside these limits fails before it uses credits or calls a
provider. A run that you start yourself then returns `400` with the reason
`saved_test_over_limits`. A scheduled run is stored as a failed run that names
the limit.

To allow more saved tests per account, change the number in the database.
`NULL` means no limit:

```sql
update sleepwalker.instance_settings set max_tests_per_user = 250 where id;
```

## Rate limits

| What is counted | Default limit | Setting on the engine |
|---|---|---|
| API requests per key | 300 per hour | `API_KEY_RATE_LIMIT_PER_HOUR` |
| Page actions in progress per account | 3 | `MAX_ACTIVE_PAGE_ACTIONS_PER_USER` |
| Runs of saved tests in progress per account that you started through the API or the CLI | 3 | `MAX_ACTIVE_MANAGED_RUNS_PER_USER` |

Page actions are serialization, prompt suggestions, trend discovery and content
scoring. Actions from API keys and MCP clients count together.

A request over a limit gets `429`. See
[Too many requests](errors.md#too-many-requests).

MCP tool calls have their own limits. See
[MCP limits](../mcp/reference/limits.md#rate-limits).

## Page fetches

The engine reads a page without running its JavaScript.

| Area | Limit |
|---|---:|
| Time for the connection, redirects and the whole page | 25 seconds |
| Size of a page | 5 MiB |
| Text used for an analysis | 60,000 characters |

A larger page is still analyzed: the part above the limit is ignored.
