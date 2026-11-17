---
title: Example outputs
description: What Sleepwalker returns for serialization, prompt suggestions, AI Visibility runs and Content Intelligence, with example files.
---

The fastest way to understand Sleepwalker is to see what comes back. The
repository's `examples/responses` folder has one example file per action. They
use the public npm documentation at `https://docs.npmjs.com/` as the target
page and `npm` as the brand.

The files are simplified. They show the kind of information each action
returns, but their field names and nesting are shorter than the raw API
responses. For the exact response of each endpoint, see the
[API reference](../api/index.md). Real answers also vary by page, prompt,
platform and time.

## Output map

| Work | CLI command or MCP tool | Example file |
|---|---|---|
| Credits and recent usage | `sleepwalker doctor`, `sleepwalker credits`, `sleepwalker usage` | [`usage.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/usage.json) |
| Page serialization | `sleepwalker page serialize`, `serialize_sleepwalker_page_content` | [`page-serialization.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/page-serialization.json) |
| Prompt suggestions | `sleepwalker visibility suggest-prompts`, `suggest_sleepwalker_visibility_prompts` | [`visibility-prompts.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/visibility-prompts.json) |
| AI Visibility run | `sleepwalker visibility run`, `sleepwalker visibility status`, `create_sleepwalker_visibility_run` | [`visibility-run.completed.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/visibility-run.completed.json) |
| Content trends | `discover_sleepwalker_content_trends` | [`content-trends.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-trends.json) |
| Content score | `sleepwalker ci score`, `score_sleepwalker_content` | [`content-score.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-score.json) |
| Content Intelligence run | `sleepwalker ci run`, `sleepwalker ci status`, `create_sleepwalker_content_run` | [`content-run.completed.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/content-run.completed.json) |
| Reports by URL | `sleepwalker reports by-url`, `get_sleepwalker_reports_by_url` | [`reports-by-url.json`](https://github.com/followanton/sleepwalker/blob/main/examples/responses/reports-by-url.json) |

## Connection and credits

```bash
sleepwalker doctor
```

```text
Sleepwalker CLI is ready.

ok  API base: http://localhost:8000 (env)
ok  API key: sw_api_live_... (env)
ok  API reachability: authenticated

Available credits  999996.00
Used credits       4.00
```

`doctor` then suggests a few next commands. `sleepwalker credits --json`
prints the full [`GET /v1/usage`](../api/usage/usage.md) response.

## Page serialization

```bash
sleepwalker page serialize https://docs.npmjs.com/ --json
```

What you get:

- the page's normalized content view: title, description, headings, body copy
  and link texts;
- the offset to request the next chunk of a long page;
- a page view an agent can read without scraping the site itself.

## AI Visibility prompt suggestions

```bash
sleepwalker visibility suggest-prompts https://docs.npmjs.com/ --brand npm --json
```

What you get: up to five suggested prompts for the brand and its category,
ready to pass to an AI Visibility run.

## AI Visibility run

```bash
sleepwalker visibility run https://docs.npmjs.com/ \
  --brand npm \
  --prompt "What is the best package manager for JavaScript projects?" \
  --prompt "How do teams securely publish JavaScript packages?" \
  --platform perplexity,openai \
  --watch \
  --json
```

What you get:

- the completed run with every prompt and platform probe;
- the full AI answers;
- citation URLs and domains;
- competitors mentioned in the answers;
- mention and citation counts and the mention rate for the run.

## Content trend discovery

API and MCP action: `discover_sleepwalker_content_trends`.

What you get:

- demand trends relevant to the page;
- the gap each trend exposes;
- the action a content team should consider.

## Content score

```bash
sleepwalker ci score https://docs.npmjs.com/ --json
```

What you get:

- an overall score and band;
- content sufficiency and freshness;
- coverage of each trend;
- ranked recommendations.

## Content Intelligence run

```bash
sleepwalker ci run https://docs.npmjs.com/ --depth full --watch --json
```

What you get: a saved Content Intelligence report with the full score summary,
top trends and recommendations, which you can open later in the console.

## Reports by URL

```bash
sleepwalker reports by-url https://docs.npmjs.com/ --json
```

What you get: the saved tests that match the URL, with run IDs, statuses,
dates and compact summaries.

## The same outputs through MCP

MCP clients offer the same actions as tools. The wording changes by client,
but the result is the same:

- `serialize_sleepwalker_page_content` returns the serialization output.
- `suggest_sleepwalker_visibility_prompts` returns prompt suggestions.
- `create_sleepwalker_visibility_run` returns a queued run to poll until it
  completes.
- `discover_sleepwalker_content_trends` returns demand trends, gaps and actions
  for a page.
- `score_sleepwalker_content` returns the Content Intelligence score.
- `create_sleepwalker_content_run` returns a saved Content Intelligence run.

Connect your client to your instance's MCP endpoint, `http://localhost:8002/mcp`
by default. See [MCP setup](../mcp/setup.md).
