---
title: Content Intelligence tools
description: Use MCP to discover trends, score a page and create Content Intelligence runs.
---

Content Intelligence compares a page with current trends in its market and
recommends what to change.

The two one-off tools answer at once and save nothing. Create a run when the
server should keep the result.

## Tools

| Tool | Purpose | Scope |
|---|---|---|
| `discover_sleepwalker_content_trends` | Find the trends that matter for a page. | `content_intelligence:trends:discover` |
| `score_sleepwalker_content` | Score a page without saving a run. | `content_intelligence:content:score` |
| `create_sleepwalker_content_run` | Queue a run for a page, or run a saved test now. | `content_intelligence:runs:create` |
| `list_sleepwalker_content_runs` | List the runs that were created for a page, newest first. | `runs:read` |
| `get_sleepwalker_content_run_status` | Read the status of a run and, if you want, its result. | `runs:read` |

Runs need both `OPENAI_API_KEY` and `PERPLEXITY_API_KEY` on the server. Trend
discovery needs only the Perplexity key, and scoring with your own trends only
the OpenAI key.

## discover_sleepwalker_content_trends

Use this when the user wants to know what the market is talking about.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Address of a public page. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |
| `extraction_mode` | string | No | Leave it out. The server fetches the HTML once, whatever the value is. |

The answer has the industry, up to five trends and their sources. It uses 1
credit.

## score_sleepwalker_content

Use this when the user wants a score, the gaps and the top recommendations right
away.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Address of a public page. |
| `trends` | object[] | No | Up to five trends from `discover_sleepwalker_content_trends`. Without them, the server discovers trends first. |
| `industry` | string | No | Name of the industry, for use with `trends`. |
| `language` | string | No | Language code such as `en` or `de`. Defaults to `en`. |
| `country` | string | No | Two-letter country code such as `US` or `DE`. Defaults to `US`. |
| `extraction_mode` | string | No | Leave it out. The server fetches the HTML once, whatever the value is. |

An agent that already has trends for the page should pass them on. The call is
then faster and uses fewer credits:

| Call | Credits |
|---|---:|
| With `trends` | 2 |
| Without `trends` | 3 |

## create_sleepwalker_content_run

Use this when the server should keep the result, or when the user wants the full
[depth](#depth).

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Conditional | Page to analyze. Send either `url` or `test_id`. |
| `test_id` | string | Conditional | Saved Content Intelligence test to run now. |
| `analysis_depth` | string | No | `score` or `full`. Defaults to `full`. |
| `language` | string | No | Language code for a run with `url`. Defaults to `en`. |
| `country` | string | No | Two-letter country code for a run with `url`. Defaults to `US`. |
| `idempotency_key` | string | No | A name you choose for this request. A second call with the same key returns the first run instead of creating another one. |

A run with `test_id` uses the language and country of the saved test, and its
result is stored with the other runs of that test.

### Depth

| Depth | Use when | Credits |
|---|---|---:|
| `score` | A score and recommendations are enough. | 3 |
| `full` | The user also wants to know which AI prompts the page could answer, and what is missing for them. | 6 |

## Polling

The answer of `create_sleepwalker_content_run` has a run ID and a `next_action`
with the exact tool and arguments for the next step. Read the status with
`get_sleepwalker_content_run_status`, every 10 to 30 seconds:

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID from `create_sleepwalker_content_run`. |
| `include_result` | boolean | No | Include the full result. Defaults to `false`. |

When the run is finished, `next_action` says how to read the full result:

- A run for a page: the same tool with `include_result: true`.
- A run of a saved test: `get_sleepwalker_run_result`.

`list_sleepwalker_content_runs` finds earlier runs for pages. It takes a
`status`, a `limit` (1 to 100, 20 by default) and `starting_after` for the next
page. Runs of saved tests are not in this list. Use the [read
tools](read-tools.md) for them.

## Example prompts

```text
Score https://www.example.com and show the top recommendations.
```

```text
Discover trends for this page first, then score the page against those trends.
```

```text
Create a full Content Intelligence run for this page and tell me when the result is ready.
```
