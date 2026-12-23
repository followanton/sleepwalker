---
title: Status and result tools
description: Use MCP to follow a run until it is finished and to read its results in small pieces.
---

The tools that create runs return a `run_id` at once. The run itself goes on in
the background. These tools follow it and read its results. All of them need the
scope `runs:read`, and none uses credits.

| Tool | Use it for |
|---|---|
| `get_sleepwalker_visibility_run_status` | The status and results of an AI Visibility run. |
| `list_sleepwalker_visibility_runs` | Finding earlier AI Visibility runs. |
| `get_sleepwalker_content_run_status` | The status and result of a Content Intelligence run. |
| `list_sleepwalker_content_runs` | Finding earlier Content Intelligence runs. |
| `get_sleepwalker_run_result` | The result of a run that belongs to a saved test. |
| `get_sleepwalker_prompt_response` | One answer of an AI Visibility run. |

## Polling pattern

```text
create the run
  -> keep the run_id
  -> read the status every 10 to 30 seconds
  -> stop when the run is finished
  -> read details only when the user needs them
```

The answers of these tools can contain `next_action`, which names the next tool
call:

| Type | Meaning |
|---|---|
| `poll_status` | The run is not finished. Call the named tool again after `poll_after_seconds`, until the status is one of `stop_when_status_in`. |
| `fetch_result` | The run is finished. Call the named tool when the user needs the full result. |
| `explain_terminal_status` | The run failed or was cancelled. Explain that to the user before you start another one. |

## Common statuses

| Status | Meaning |
|---|---|
| `queued` | The run waits for the worker. |
| `partially_queued` | The balance covered only some of the probes. The others were skipped. |
| `running` | Work has started. |
| `completed` | The run is finished, and its results are available. |
| `partially_completed` | The run is finished, but some probes failed or were cancelled. |
| `failed` | The run ended without a result. |
| `cancelled` | The run was stopped. |

See [Enums](../../reference/enums.md) for every status value.

When a run stays `queued`, the worker is probably not running. See
[Troubleshooting](../reference/troubleshooting.md#a-run-stays-queued).

## Include flags

The status tools return compact answers unless you ask for more:

| Tool | Flag | Adds |
|---|---|---|
| `get_sleepwalker_visibility_run_status` | `include_probes` | The status of each probe. On by default. |
| `get_sleepwalker_visibility_run_status` | `include_results` | The answers, with their citations and search traces. |
| `get_sleepwalker_content_run_status` | `include_result` | The full Content Intelligence result. |

Large answers are hard to handle for many MCP clients, so set `include_results`
and `include_result` only when the user needs the details.

## Single answers

`get_sleepwalker_prompt_response` reads one answer of any AI Visibility run,
from a saved test or created directly. For a large run, this works better than
`include_results`. The answer has the text, the model that wrote it, its
citations and its [search
trace](../../workflows/ai-visibility.md#search-traces). See [Read
tools](read-tools.md#get_sleepwalker_prompt_response) for the inputs.

## Example prompts

```text
Check this Sleepwalker run until it is finished, then summarize the result.
```

```text
Show me the first answer of this AI Visibility run, with its citations.
```
