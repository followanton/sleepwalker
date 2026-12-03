---
title: MCP limits
description: Payload, polling, rate and safety limits for the Sleepwalker MCP server.
---

MCP clients work best with bounded responses. Sleepwalker keeps list and
result payloads compact and offers drilldown tools for larger data.

## Tool limits

| Area | Limit |
|---|---|
| `list_sleepwalker_tests` | Maximum 50 tests. |
| `get_sleepwalker_summaries` | 1 to 30 days, maximum 100 summaries. |
| `get_sleepwalker_test_results` | Maximum 5 runs. |
| `get_sleepwalker_reports_by_url` | Maximum 20 reports. |
| `list_sleepwalker_visibility_runs` | Maximum 100 runs. |
| `list_sleepwalker_content_runs` | Maximum 100 runs. |
| Page serialization chunks | `max_chars` is capped at 25,000. |
| Prompt response chunks | `max_chars` is capped at 25,000. |
| Content recommendations | Compact recommendation sets by default. |

See [Limits](../../reference/limits.md) for the limits shared with the API.

## Rate limits

| Calls | Default limit | Setting |
|---|---|---|
| Tool calls, except run status polls | 60 per user per hour | `MCP_RATE_LIMIT_PER_HOUR` |
| Run status polls | 1,200 per user per hour | `MCP_STATUS_RATE_LIMIT_PER_HOUR` |

A call over the limit fails with a rate limit error. Rejected calls do not
count toward the limit.

Each account can also have only 3 page actions in progress at the same time
(`MAX_ACTIVE_PAGE_ACTIONS_PER_USER` on the engine): serialization, prompt
suggestions, trend discovery and content scoring, counted together with the
console and API keys. Another call fails with the reason
`too_many_active_actions` until one of them finishes, so agents should not run
more than a few of these tools in parallel.

## Large visibility runs

Use one run creation call for batch work.

Good:

```text
create_sleepwalker_visibility_run with 100 prompts x 4 platforms
```

Avoid:

```text
400 separate MCP calls, one for each prompt and platform pair
```

Read large runs through status summaries, probe rows and prompt response
drilldowns.

## Polling

Poll saved run status every 10 to 30 seconds. Avoid tight loops: if a run is
still queued or running, wait before polling again.

## Response size

Use:

- `max_chars` and `offset` for long serialized pages;
- `get_sleepwalker_prompt_response` for one prompt response at a time;
- `include_result` and `include_results` only when the user needs full details.

## URL safety

Sleepwalker rejects unsafe or unsupported URLs before any work starts. Agents
should send normal public `http` or `https` URLs. The engine does not fetch
`localhost`, private networks or URLs that contain credentials.
