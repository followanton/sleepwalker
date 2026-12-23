---
title: Read tools
description: MCP tools that list saved tests and read their reports, results and recurring recommendations.
---

Read tools let agents look at the saved tests of an account and at the results
of their runs. They change nothing and use no credits.

| Tool | Use it for | Scope |
|---|---|---|
| `list_sleepwalker_tests` | List the saved tests. | `tests:read` |
| `get_sleepwalker_summaries` | Scan the recent runs of all saved tests. | `runs:read` |
| `get_sleepwalker_test_results` | Read the settings and the latest runs of one saved test. | `runs:read` |
| `get_sleepwalker_reports_by_url` | Find saved tests and their runs by page address. | `runs:read` |
| `get_sleepwalker_run_result` | Read one complete run of a saved test. | `runs:read` |
| `get_sleepwalker_prompt_response` | Read one AI answer from any AI Visibility run. | `runs:read` |
| `get_sleepwalker_consistent_recommendations` | Find Content Intelligence recommendations that keep coming back. | `runs:read` |

These tools read the runs of saved tests. Runs that an agent or the API created
directly have [their own tools](run-status.md). Only
`get_sleepwalker_prompt_response` works for both.

Where a tool takes a `test_type`, use `content_intelligence` or `ai_visibility`.
In the answers, AI Visibility tests have the type `ai_citations`.

## list_sleepwalker_tests

| Input | Type | Required | Notes |
|---|---|---:|---|
| `limit` | integer | No | 1 to 100. Defaults to 50. |
| `test_type` | string | No | Only tests of this type. |
| `brand_name` | string | No | Only tests for this brand. |
| `starting_after` | string | No | The `next_starting_after` value of the previous page. |

The newest tests come first. When `has_more` is `true`, there is another page.
The list shows the settings of each test and the number of its prompts, but not
the prompts. `get_sleepwalker_test_results` returns them.

Use this tool first when the agent needs a `test_id`.

## get_sleepwalker_summaries

| Input | Type | Required | Notes |
|---|---|---:|---|
| `days` | integer | No | 1 to 30. Defaults to 30. |
| `limit` | integer | No | 1 to 100. Defaults to 50. |
| `test_id` | string | No | Only runs of this saved test. |
| `test_type` | string | No | Only runs of this type. |
| `brand_name` | string | No | Only runs for this brand. |

Each summary has the main numbers of a run and the change since the run before
it. Use it when the user asks what is new.

## get_sleepwalker_test_results

| Input | Type | Required | Notes |
|---|---|---:|---|
| `test_id` | string | Yes | ID of a saved test. |
| `limit` | integer | No | 1 to 5 runs. Defaults to 5. |

Returns the test with all its settings, prompts included, and a summary of its
latest runs from the last 30 days.

## get_sleepwalker_reports_by_url

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Address of the page. |
| `test_type` | string | No | Only tests of this type. |
| `days` | integer | No | 1 to 365. Defaults to 90. |
| `limit` | integer | No | 1 to 20 runs for each test. Defaults to 5. |

Use this when the user starts with a page and not with the name of a test.

## get_sleepwalker_run_result

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID of a run of a saved test. |

Returns the complete result of the run. For AI Visibility, it shows the first
600 characters of each AI answer. Read a whole answer with
`get_sleepwalker_prompt_response`.

## get_sleepwalker_prompt_response

| Input | Type | Required | Notes |
|---|---|---:|---|
| `run_id` | string | Yes | ID of an AI Visibility run, from a saved test or created directly. |
| `result_index` | integer | No | Position in the list of all results of the run, starting at 0. |
| `platform` | string | No | Only count answers of this platform. |
| `prompt_index` | integer | No | Position among the results, or among those of `platform`. Defaults to 0. |
| `include_citations` | boolean | No | Defaults to `true`. When `false`, the citations and the pages in `search_trace` are left out, and only their counts are returned. |
| `max_chars` | integer | No | 1 to 25,000. Defaults to 12,000. |
| `offset` | integer | No | Where to continue in a long answer. |

Returns the text of one AI answer, its citations and the model that wrote it.

`search_trace` holds the web searches that the platform reported before it
answered, with their queries and the pages they returned. It is `null` when
nothing was recorded. See [Search
traces](../../workflows/ai-visibility.md#search-traces).

## get_sleepwalker_consistent_recommendations

| Input | Type | Required | Notes |
|---|---|---:|---|
| `test_id` | string | Yes | ID of a saved Content Intelligence test. |
| `runs` | integer | No | How many of the latest runs to compare, 1 to 10. Defaults to 5. |
| `min_frequency` | integer | No | In how many of them a recommendation must appear. Defaults to 2. |

Use this when the user asks what to change first on a page.

## Example prompts

```text
List my Sleepwalker tests and show the latest AI Visibility runs.
```

```text
Find reports for https://www.example.com and summarize the latest result.
```

```text
Which recommendations keep coming back for our hiking jacket guide?
```
