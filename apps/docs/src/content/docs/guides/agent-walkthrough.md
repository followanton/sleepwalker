---
title: Agent walkthrough
description: Connect an agent to your Sleepwalker instance through MCP and let it check how a brand shows up in AI answers.
---

An agent connected through MCP can run the same AI Visibility and Content
Intelligence work as a person in the console. The result is the same either
way: a saved run with answers, citations, recommendations, credits and status
that the console, API, CLI and MCP can all read.

## The loop

```text
your agent --MCP tool call--> Sleepwalker MCP server --> engine
                                                           |
               checks scope, URL and credits <-------------+
                                                           |
               AI Visibility, Content Intelligence, serialization
                                                           |
your agent <--reads results-- saved runs, credits, activity <+
```

Connect once, then ask your agent in plain language. The agent picks the
tool, Sleepwalker runs the action, and the result is saved.

## Connect

Your instance's MCP endpoint is `http://localhost:8002/mcp` by default.

- **Bearer token.** Create a token on the console's **MCP** screen and send it
  as `Authorization: Bearer <token>`. This works for local and custom clients.
- **OAuth.** Available when you have configured it on a public HTTPS address.
  The client opens a sign-in page and no long-lived token is copied around.

See [MCP setup](../mcp/setup.md) for client configuration.

## Tool catalog

Read tools are free:

| Tool | What it does |
|---|---|
| `list_sleepwalker_tests` | List your saved tests. |
| `get_sleepwalker_test_results` | Read results for a saved test. |
| `get_sleepwalker_reports_by_url` | Find recent reports for a URL. |
| `get_sleepwalker_run_result` | Read one saved run result. |
| `list_sleepwalker_visibility_runs` | List AI Visibility runs. |
| `get_sleepwalker_visibility_run_status` | Status and results for a run. |
| `list_sleepwalker_visibility_models` | Selectable AI models and their credit prices. |
| `list_sleepwalker_content_runs` | List Content Intelligence runs. |
| `get_sleepwalker_content_run_status` | Status and result for a run. |
| `get_sleepwalker_prompt_response` | The full answer for one probe. |
| `get_sleepwalker_summaries` | Compact recent run summaries. |
| `get_sleepwalker_consistent_recommendations` | Recommendations that recur across runs. |

Action tools use credits:

| Tool | What it does | Credits |
|---|---|---|
| `serialize_sleepwalker_page_content` | URL to clean, structured content. | 1 |
| `suggest_sleepwalker_visibility_prompts` | Prompt ideas for a brand. | 1 |
| `create_sleepwalker_visibility_run` | Queue an AI Visibility run. | Per probe |
| `cancel_sleepwalker_visibility_run` | Stop a run's queued probes. | Releases reserved credits |
| `discover_sleepwalker_content_trends` | Find relevant demand for a page. | 1 |
| `score_sleepwalker_content` | Score a page and get fixes. | 2 or 3 |
| `create_sleepwalker_content_run` | Saved Content Intelligence run. | 3 or 6 |

See [MCP tools](../mcp/tools/index.md) for inputs and outputs.

## Walkthrough: check a brand in AI answers

This is an example conversation once Sleepwalker is connected. The brand,
prompts and numbers are illustrative.

> **You:** Check how Acme Outdoor shows up in AI answers to buyer questions
> about hiking gear. Use Perplexity and ChatGPT.

The agent calls `suggest_sleepwalker_visibility_prompts` for
`https://www.example.com`, picks a few buyer-intent prompts and calls
`create_sleepwalker_visibility_run` with those prompts on `perplexity` and
`openai`. It then polls `get_sleepwalker_visibility_run_status` until the run
completes.

> **Agent:** Across 6 prompts on Perplexity and ChatGPT, Acme Outdoor appeared
> in 4 of 12 answers (33%). Perplexity cited your site twice. ChatGPT named a
> competitor in 5 of 6 answers and did not cite you. Should I check why?

> **You:** Yes, check our jackets page.

The agent calls `score_sleepwalker_content` on the jackets URL, reads the
gaps and returns specific fixes ranked by impact, with the run IDs so you can
open the full evidence in the console.

The whole exchange uses scoped access and your instance's credits. The run is
saved, so a weekly report or your own code can read the same data later.

## Make it recurring

Point a scheduled agent at the same tools to get a standing monitor: a weekly
run, a short comparison with the week before and a note when the mention rate
moves. The [cookbook](cookbook.md) has a code version of the same idea.

## Where results live

Everything an agent runs shows up in the console with full drilldowns and is
readable through the API and CLI.
