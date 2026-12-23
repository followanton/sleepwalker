---
title: AI Visibility runs
description: Use MCP to ask AI platforms your prompts, read the answers and cancel a run.
---

An AI Visibility run sends prompts to AI platforms and checks whether the
answers mention a target entity, such as a brand. One probe is one prompt sent
to one platform.

A run happens once, and the server keeps its results. For a check that repeats,
create a [saved test](saved-tests.md).

## Tools

| Tool | Purpose | Scope |
|---|---|---|
| `create_sleepwalker_visibility_run` | Queue an AI Visibility run. | `visibility:runs:create` |
| `cancel_sleepwalker_visibility_run` | Cancel the queued probes of a run and release their credits. | `visibility:runs:create` |
| `list_sleepwalker_visibility_models` | List the models of each platform, with their credits per probe. | `runs:read` |
| `list_sleepwalker_visibility_runs` | List the runs, newest first. | `runs:read` |
| `get_sleepwalker_visibility_run_status` | Read the status of a run and, if you want, its results. | `runs:read` |
| `get_sleepwalker_prompt_response` | Read one answer with its citations and search trace. | `runs:read` |

## create_sleepwalker_visibility_run

Use this when the user wants answers from the AI platforms. For prompt ideas
alone, use [prompt suggestions](prompt-suggestions.md).

### Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Page of the target entity. The answers and their citations are checked for this page and its domain. |
| `target_entity` | string | Yes | Brand, product or other entity to look for in the answers. |
| `prompts` | string[] | Conditional | 1 to 100 prompts for matrix mode. |
| `platforms` | string[] | Conditional | Platforms for matrix mode: any of `openai`, `perplexity`, `grok` and `gemini`. Labels such as `ChatGPT` and `Google Gemini` work too. |
| `models` | object | No | Model for each platform in matrix mode, for example `{"openai": "latest"}`. See [Model selection](#model-selection). |
| `probes` | object[] | Conditional | [Explicit probes](#explicit-probes) instead of `prompts` and `platforms`. |
| `competitors` | string[] | No | Up to 10 competitor names to look for as well. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |
| `idempotency_key` | string | No | A name you choose for this request. A second call with the same key returns the first run instead of creating another one. |

Send either `prompts` and `platforms`, or `probes`. A run can have up to 400
probes.

The server needs a provider key for every platform in the request.
`list_sleepwalker_visibility_models` shows the platforms that have one.

## Matrix mode

Use matrix mode when every prompt goes to every platform, with the same target
entity, language and country.

Example user request:

```text
Run these 10 AI Visibility prompts for Acme Outdoor on every available platform.
```

The agent should call `create_sleepwalker_visibility_run` once, with all prompts
and platforms. It should not send a separate call for each combination.

## Explicit probes

Use explicit probes when the prompts, models or countries differ from one
platform to the next. Each probe can have these fields:

| Field | Required | Notes |
|---|---:|---|
| `prompt` | Yes | Prompt text. |
| `platform` | Yes | Platform to ask. |
| `model` | No | Model ID, or the keyword `latest`, `prior` or `default`. See [Model selection](#model-selection). |
| `language` | No | Overrides the language of the run. |
| `country` | No | Overrides the country of the run. |
| `target_entity` | No | Overrides the target entity of the run. |

## Model selection

Every platform uses its default model unless you choose another one:

- In matrix mode, pass a `models` map, for example
  `{"openai": "latest", "gemini": "gemini-4-argon"}`.
- With explicit probes, set `model` on single probes.

A value is a model ID from `list_sleepwalker_visibility_models` or a keyword:
`latest` (the current flagship), `prior` (the previous generation) or `default`.
The server turns a keyword into the current model when it creates the run. Use
an exact ID when a study depends on one version.

Each model has its own credits per probe, the default models included. An agent
should call `list_sleepwalker_visibility_models` and add up `credits_per_probe`
before it names a cost. A model that does not exist makes the call fail before
any credits are reserved.

## Response shape

```json
{
  "visibility_run": {
    "run_id": "22222222-...",
    "status": "queued",
    "estimated_credits": "55.00",
    "reserved_credits": "55.00",
    "probe_count": 20,
    "queued_probe_count": 20,
    "skipped_probe_count": 0,
    "prompt_count": 5,
    "platform_count": 4
  },
  "next_action": {
    "version": 1,
    "type": "poll_status",
    "tool": "get_sleepwalker_visibility_run_status",
    "arguments": {
      "run_id": "22222222-...",
      "include_probes": true,
      "include_results": false
    },
    "poll_after_seconds": 15,
    "stop_when_status_in": ["cancelled", "completed", "failed", "partially_completed"]
  }
}
```

The run's ID, status and counts are under `visibility_run`. `next_action` tells
the agent what to do next: here, to poll the status tool instead of creating
another run.

## Partial queueing

When the balance covers only part of a run, the server queues the probes it can
pay for and marks the others as skipped. The user can still read the answers of
the probes that ran.

```json
{
  "visibility_run": {
    "status": "partially_queued",
    "probe_count": 100,
    "queued_probe_count": 37,
    "skipped_probe_count": 63,
    "skipped_reason": "insufficient_credits"
  }
}
```

## Polling

Read the status of a run with `get_sleepwalker_visibility_run_status`:

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID from `create_sleepwalker_visibility_run`. |
| `include_probes` | boolean | No | Include the status of each probe. Defaults to `true`. |
| `include_results` | boolean | No | Include the answers. Defaults to `false`. |
| `results_offset` | integer | No | With `include_results`, skip this many answers. |
| `results_limit` | integer | No | With `include_results`, return at most this many answers, 1 to 400. |

Poll every 10 to 30 seconds. A finished run has a summary with `mention_rate`,
`overall_score` and `overall_band`. For AI Visibility, `overall_score` is the
mention rate across the successful probes. The summary always covers the whole
run.

For a large run, read the summary first. Then page through the answers with
`results_offset` and `results_limit`, or read single answers with
`get_sleepwalker_prompt_response`.

`list_sleepwalker_visibility_runs` finds earlier runs. It takes a `status`, a
`limit` (1 to 100, 20 by default) and `starting_after` for the next page. Runs
of saved tests are not in this list. Use the [read tools](read-tools.md) for
them.

## Credits

Each probe uses the `credits_per_probe` of its model. A run reserves the sum
when it is created. A probe that fails without a usable answer gives its credits
back.

| Request | Probes | Credits |
|---|---:|---:|
| 5 prompts x 4 platforms with default models (1 + 1 + 6 + 3 credits) | 20 | 55 |
| 30 prompts x Perplexity with the default model | 30 | 30 |
| 10 prompts x one platform with a model that uses 6 credits | 10 | 60 |

## Cancelling a run

`cancel_sleepwalker_visibility_run` stops a run that turned out bigger or more
expensive than intended. Pass the `run_id` from
`create_sleepwalker_visibility_run`. The tool does not work for the runs of
saved tests.

- Probes that wait in the queue never run, and their reserved credits go back to
  the account.
- Probes that already started finish normally and use their credits. Their
  answers stay available. Until the last one is done, the answer says
  `billing_pending: true`.
- If a cancelled run still does not end, for example because the worker crashed,
  call the tool again. That ends the probes that hang.
- A call for a finished run changes nothing.

An agent should ask the user before it cancels a run, and then poll the status
until the run is finished.

## Example prompts

```text
Create an AI Visibility run for Acme Outdoor with these prompts on every available platform, then poll until it completes.
```

```text
Cancel visibility run 22222222, I picked the wrong model.
```

```text
Check whether Acme Outdoor is mentioned for "best waterproof hiking jackets" on one platform.
```
