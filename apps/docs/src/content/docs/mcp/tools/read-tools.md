---
title: Read tools
description: MCP tools for inspecting saved Sleepwalker tests and reports.
---

Read tools let agents inspect existing Sleepwalker data that belongs to the
authenticated account.

They do not create runs and do not use credits.

Required scopes:

```text
tests:read
runs:read
```

## Tool summary

| Tool | Use it for | Scope |
|---|---|---|
| `list_sleepwalker_tests` | List saved Content Intelligence and AI Visibility tests. | `tests:read` |
| `get_sleepwalker_summaries` | Scan compact recent run summaries. | `runs:read` |
| `get_sleepwalker_test_results` | Fetch the latest run history for one saved test. | `runs:read` |
| `get_sleepwalker_reports_by_url` | Find the account's reports that match a URL. | `runs:read` |
| `get_sleepwalker_run_result` | Fetch one structured run result. | `runs:read` |
| `get_sleepwalker_prompt_response` | Fetch one capped AI Visibility prompt response. | `runs:read` |
| `get_sleepwalker_consistent_recommendations` | Find recurring Content Intelligence recommendations. | `runs:read` |

## list_sleepwalker_tests

Lists saved tests for the authenticated account.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `limit` | integer | No | Maximum 50. |
| `test_type` | string | No | `content_intelligence` or `ai_citations`. |
| `brand_name` | string | No | Filters by brand name. |

Use this first when the agent needs a `test_id`.

## get_sleepwalker_summaries

Returns compact run summaries before the agent drills into specific results.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `days` | integer | No | 1 to 30. |
| `limit` | integer | No | Maximum 100. |
| `test_id` | string | No | Filter to one saved test. |
| `test_type` | string | No | `content_intelligence` or `ai_citations`. |
| `brand_name` | string | No | Filter by brand name. |

Use this when the user asks for a recent overview of the account.

## get_sleepwalker_test_results

Fetches the compact latest run history for one saved test.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `test_id` | string | Yes | ID of a saved test the account owns. |
| `limit` | integer | No | Maximum 5. |

Use `get_sleepwalker_run_result` next when the user chooses a specific run.

## get_sleepwalker_reports_by_url

Finds saved tests and recent reports that match a URL.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | URL to search for. |
| `test_type` | string | No | `content_intelligence` or `ai_citations`. |
| `days` | integer | No | 1 to 365. |
| `limit` | integer | No | Maximum 20. |

Use this when the user starts with a URL instead of a test name.

## get_sleepwalker_run_result

Fetches one structured run result.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID of a run the account owns. |

For AI Visibility runs, raw prompt responses are not returned as one large
payload. Use `get_sleepwalker_prompt_response` for them.

## get_sleepwalker_prompt_response

Fetches one AI Visibility prompt response chunk.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID of an AI Visibility run the account owns. |
| `result_index` | integer | No | Flattened result index. |
| `platform` | string | No | Platform filter. |
| `prompt_index` | integer | No | Prompt index. Defaults to 0. |
| `include_citations` | boolean | No | Defaults to true. When false, the citations and the pages in `search_trace` are left out, and only their counts are returned. |
| `max_chars` | integer | No | 1 to 25,000. |
| `offset` | integer | No | Use for long responses. |

Use this when the user wants the actual answer text, the citations or one
specific prompt and platform response.

The response also has `search_trace`: the web searches the platform reported
before it answered, with their queries and the pages they returned. It is
`null` when none was recorded. See
[Search traces](../../workflows/ai-visibility.md#search-traces).

## get_sleepwalker_consistent_recommendations

Finds recommendations that recur across recent Content Intelligence runs.

| Input | Type | Required | Notes |
|---|---|---:|---|
| `test_id` | string | Yes | ID of a Content Intelligence test the account owns. |
| `runs` | integer | No | 1 to 10. |
| `min_frequency` | integer | No | Minimum number of runs a recommendation must appear in. |

Use this when the user asks what keeps coming up across repeated checks.

## Example prompts

```text
List my Sleepwalker tests and show the latest AI Visibility runs.
```

```text
Find reports for https://www.example.com and summarize the latest result.
```

```text
Open the latest visibility run and fetch the first Perplexity prompt response.
```
