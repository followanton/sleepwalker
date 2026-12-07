---
title: AI Visibility runs
description: Use MCP to queue, cancel and inspect AI Visibility probe runs.
---

AI Visibility runs test how AI platforms answer prompts about a target entity.

One probe is one prompt sent to one platform for one target entity.

## Tools

| Tool | Purpose | Scope |
|---|---|---|
| `create_sleepwalker_visibility_run` | Queue a saved AI Visibility run. | `visibility:runs:create` |
| `cancel_sleepwalker_visibility_run` | Cancel a run's queued probes and release their credits. | `visibility:runs:create` |
| `list_sleepwalker_visibility_models` | List selectable AI models per platform, with their credits per probe. | `runs:read` |
| `list_sleepwalker_visibility_runs` | List direct AI Visibility runs. | `runs:read` |
| `get_sleepwalker_visibility_run_status` | Poll one run and optionally include results. | `runs:read` |
| `get_sleepwalker_prompt_response` | Fetch one probe's full response, citations and search trace. | `runs:read` |

## create_sleepwalker_visibility_run

Use this when the user wants probe results that are saved and reportable, not
just prompt ideas.

### Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Target URL. |
| `target_entity` | string | Yes | Brand, product or entity to detect. |
| `prompts` | string[] | Conditional | Prompt list for matrix mode. |
| `platforms` | string[] | Conditional | Platform list for matrix mode. Canonical values are recommended, but common labels such as `ChatGPT`, `Perplexity AI`, `Grok` and `Google Gemini` are accepted. |
| `models` | object | No | Model per platform for matrix mode, for example `{"openai": "latest"}`. See [Model selection](#model-selection). |
| `probes` | object[] | Conditional | Explicit probe rows. Each one can set `model`. |
| `competitors` | string[] | No | Competitor names to detect. |
| `language` | string | No | ISO 639-1 output language. Defaults to `en`. Use `de` for German. |
| `country` | string | No | ISO 3166-1 market. Defaults to `US`. Use `DE` for Germany. |
| `idempotency_key` | string | No | Retry-safe key. |

Send either:

- `prompts` and `platforms`, or
- `probes`.

The platforms must be ones your instance has a provider key for. Call
`list_sleepwalker_visibility_models` to see them.

## Matrix mode

Use matrix mode when the same target entity and locale apply to every prompt
and platform combination.

Example user request:

```text
Run these 10 AI Visibility prompts for Acme Outdoor on every available platform.
```

The agent should call `create_sleepwalker_visibility_run` once with a prompt
list and a platform list. It should not send dozens or hundreds of separate
tool calls.

## Explicit probes

Use explicit probes when each row needs its own metadata.

Each probe can include:

| Field | Required | Notes |
|---|---:|---|
| `prompt` | Yes | Prompt text. |
| `platform` | Yes | Supported platform value or common platform label. |
| `model` | No | Pin the AI model: a model ID, or the keyword `latest`, `prior` or `default`. See [Model selection](#model-selection). |
| `language` | No | Probe language. |
| `country` | No | Probe market. |
| `target_entity` | No | Overrides the top-level target entity. |

## Model selection

Every platform runs its default model unless another one is chosen, and every
model, defaults included, has its own credits per probe. Choose a model in one of
two ways:

- Matrix mode: pass a `models` map, for example
  `{"openai": "latest", "gemini": "gemini-4-argon"}`.
- Explicit probes: set `model` on individual probes.

Values are a model ID from `list_sleepwalker_visibility_models` or a role
keyword: `latest` (the current flagship), `prior` (the previous generation) or
`default`. Keywords resolve to the platform's current model when the run is
created. Pin an exact ID when a study depends on a specific version.

Credits per probe differ by model, not just by tier, so call
`list_sleepwalker_visibility_models` and add up `credits_per_probe` before you
quote a cost. Invalid selections fail before any credits are reserved.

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
    "poll_after_seconds": 15
  }
}
```

The run's ID, status and counts are under `visibility_run`. `next_action`, next
to it, tells MCP clients what to do next. For queued or running work, poll the
status tool instead of creating another run.

## Partial queueing

If the account has enough credits for only part of a run, Sleepwalker queues
the probes it can fund and marks the rest as skipped. The user can still read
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

After queueing a run, use `get_sleepwalker_visibility_run_status`:

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | Run returned by create. |
| `include_probes` | boolean | No | Defaults to true. |
| `include_results` | boolean | No | Defaults to false. |
| `results_offset` | integer | No | With `include_results`, skip this many results. |
| `results_limit` | integer | No | With `include_results`, return at most this many results. |

Poll every 10 to 30 seconds. For large runs, read the compact status first,
then page through results with `results_offset` and `results_limit`, or fetch a
single answer with `get_sleepwalker_prompt_response`. The summary always covers
the full run.

Completed runs include a compact summary with `mention_rate`, `overall_score`
and `overall_band`. For AI Visibility, `overall_score` is the mention rate
across successful probes.

When a compact status response is complete, `next_action` points back to
`get_sleepwalker_visibility_run_status` with `include_results: true`, so the
client fetches the full answers and citations only when needed.

## Credits

A queued probe costs its model's `credits_per_probe` from
`list_sleepwalker_visibility_models`. A run reserves the sum of its probes'
credits.

| Request | Probes | Credits |
|---|---:|---:|
| 5 prompts x 4 platforms, all defaults (1 + 1 + 6 + 3 credits) | 20 | 55 |
| 30 prompts x Perplexity, default | 30 | 30 |
| 10 prompts, one platform pinned to a model that uses 6 credits | 10 | 60 |

## Cancelling a run

Stop a run that turned out bigger or more expensive than intended with
`cancel_sleepwalker_visibility_run`.

Pass the `run_id` of a direct run created with
`create_sleepwalker_visibility_run`. Saved test runs cannot be cancelled this
way.

- Probes that no worker has picked up never run, and their reserved credits
  return to the account.
- Probes a worker already claimed finish and settle normally. Completed results
  stay available.
- While claimed probes finish, the response reports `billing_pending: true`.
  The remaining release happens when the last one completes.
- If the run looks stuck without progress, for example after a worker crash,
  cancel again to force the remainder out.
- The call is idempotent: repeating it, or cancelling a finished run, changes
  nothing.

Agents should confirm with the user before cancelling, then poll
`get_sleepwalker_visibility_run_status` until the run is terminal. The released
amount equals the reserved credits minus the settled credits.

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
