---
title: MCP limits
description: Result sizes, rate limits and polling intervals of the Sleepwalker MCP server.
---

MCP clients work best with small answers. The server therefore limits how much
one call returns, and has tools that read the details in pieces.

## Tool limits

| Tool | Limit |
|---|---|
| `list_sleepwalker_tests` | 100 tests for each page, 50 by default |
| `list_sleepwalker_visibility_runs`, `list_sleepwalker_content_runs` | 100 runs for each page, 20 by default |
| `get_sleepwalker_summaries` | 100 runs of the last 30 days |
| `get_sleepwalker_test_results` | 5 runs of the last 30 days |
| `get_sleepwalker_reports_by_url` | 20 runs for each test, up to 365 days back |
| `get_sleepwalker_consistent_recommendations` | The last 10 runs |
| `get_sleepwalker_visibility_run_status` with `include_results` | 400 answers |
| `serialize_sleepwalker_page_content`, `get_sleepwalker_prompt_response` | 25,000 characters for each call, 12,000 by default |
| `suggest_sleepwalker_visibility_prompts` | 5 prompts |
| `discover_sleepwalker_content_trends` | 5 trends |

[Limits](../../reference/limits.md) lists the limits for prompts, saved tests
and page fetches. They are the same for the API and the CLI.

## Rate limits

| Calls | Default limit | Setting |
|---|---|---|
| All tools except the two below | 60 per token per hour | `MCP_RATE_LIMIT_PER_HOUR` |
| `get_sleepwalker_visibility_run_status` and `get_sleepwalker_content_run_status` | 1,200 per token per hour | `MCP_STATUS_RATE_LIMIT_PER_HOUR` |

Each token has its own count, so one busy client does not stop another one. A
call over the limit fails with `MCP rate limit exceeded`. Such calls do not
count themselves, so waiting helps even when a client keeps trying.

An account can also have only three page actions in progress at the same time:
serialization, prompt suggestions, trend discovery and content scoring. The API
and MCP clients count together. Another call fails with the reason
`too_many_active_actions` until one of them is done. The setting is
`MAX_ACTIVE_PAGE_ACTIONS_PER_USER` on the engine.

## Large visibility runs

Create one run for all prompts and platforms. For example, one call of
`create_sleepwalker_visibility_run` can ask 100 prompts on four platforms. The
same work in 400 separate calls would reach the rate limit after 60.

Read the summary of a large run first, then [single
answers](../tools/run-status.md#single-answers).

## Polling

Read the status of a run every 10 to 30 seconds. `next_action` suggests 15. More
frequent calls do not make a run faster.

## Response size

- Use `max_chars` and `offset` for long pages and long answers.
- Read one AI answer at a time with `get_sleepwalker_prompt_response`.
- Set `include_result` and `include_results` only when the user needs all
  details.

## URL safety

The server fetches only public `http` and `https` addresses. It refuses
`localhost`, private networks and addresses that contain a user name or
password, before any work starts.
