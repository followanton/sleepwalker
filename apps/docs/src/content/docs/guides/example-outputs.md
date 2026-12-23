---
title: Example outputs
description: Example files with the answer of every main action, and what to look for in each of them.
---

The folder
[`examples/responses`](https://github.com/followanton/sleepwalker/tree/main/examples/responses)
in the repository has one JSON file for each kind of answer. The files have the
same fields as the answers of the [API](../api/index.md). The CLI prints the same
JSON when you add `--json`. The MCP tools return the same data, some of it in a
shorter form.

The data is fictional: the brand Acme Outdoor, its competitor Northwind
Outfitters and pages on `example.com`. Your answers depend on the page, the
prompts, the platforms and the day.

| Work | How to get it | Example file |
|---|---|---|
| AI Visibility run | `sleepwalker visibility status <run_id> --results`, `get_sleepwalker_visibility_run_status` | [`visibility-run.completed.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/visibility-run.completed.json) |
| Prompt suggestions | `sleepwalker visibility suggest-prompts`, `suggest_sleepwalker_visibility_prompts` | [`visibility-prompts.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/visibility-prompts.json) |
| Content Intelligence run | `sleepwalker ci status <run_id> --result`, `get_sleepwalker_content_run_status` | [`content-run.completed.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-run.completed.json) |
| Content score | `sleepwalker ci score`, `score_sleepwalker_content` | [`content-score.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-score.json) |
| Content trends | `sleepwalker ci trends`, `discover_sleepwalker_content_trends` | [`content-trends.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-trends.json) |
| Page serialization | `sleepwalker page serialize`, `serialize_sleepwalker_page_content` | [`page-serialization.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/page-serialization.json) |
| Saved test | `sleepwalker tests create`, `create_sleepwalker_test` | [`saved-test.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/saved-test.json) |
| Runs of a saved test | `sleepwalker tests results <test_id>`, `get_sleepwalker_test_results` | [`saved-test-runs.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/saved-test-runs.json) |
| One run of a saved test | `sleepwalker tests results <test_id> --run <run_id>`, `get_sleepwalker_run_result` | [`saved-test-run.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/saved-test-run.json) |
| Reports by URL | `sleepwalker reports by-url`, `get_sleepwalker_reports_by_url` | [`reports-by-url.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/reports-by-url.json) |
| Credits and usage | `sleepwalker credits`, `sleepwalker usage` | [`usage.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/usage.json) |

## AI Visibility

An AI Visibility run asks two platforms two questions, which makes four answers.

- `summary` has the result in numbers: `mention_rate`, how many answers name the
  brand or cite its site, and the same counts for each competitor.
- `ca_result.results` has every answer with its text in `response_text`, its
  sources in `citations` and the web searches of the platform in `search_trace`.
- `probes` lists the status and the credits of every question.

[Get visibility run](../api/visibility/get-run.md) explains all fields.

## Content Intelligence

`content-score.json` is a single check, and `content-run.completed.json` is a
stored run with the `full` analysis.

- `overall_score` and `overall_band` rate the page.
- `sufficiency` says how well the page covers its topic, and `freshness` how
  current it is.
- `trend_scores` names a gap and a recommendation for each trend.
- `prompt_satisfaction`, only in a `full` run, says which questions the page
  could answer and what is missing.

[Get content run](../api/content-intelligence/get-run.md) explains all fields.

## Saved tests

`saved-test-runs.json` shows how a result changes. The newest run has a mention
rate of 50 and a `delta_mention_rate` of -25, because the run before it had 75.
`platform_deltas` shows where the change comes from.

[Read results](../api/tests/runs.md) explains the list and the complete run.
