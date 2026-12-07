---
title: Console overview
description: How the Sleepwalker console fits next to the API, MCP and CLI, and what each screen is for.
---

The console is the web app where people sign up, run checks and review
results. On a local instance it runs at `http://localhost:3000`.

It answers questions such as:

- What has been tested?
- Which runs completed?
- Which pages and prompts perform well?
- Where are the AI Visibility and Content Intelligence gaps?
- Which reports deserve a closer look?

## Screens

| Screen | Path | What it is for |
|---|---|---|
| **Track AI Visibility** | | Quick run: send prompts about a brand to the AI platforms your instance offers. |
| **Analyze content** | | Quick run: score a page with Content Intelligence. |
| **Console** | `/` | Saved tests and full results, with drilldowns into answers, citations, scores and recommendations. |
| **Activity logs** | `/activity` | The request log: volume, credits, source and status. See [Activity](activity.md). |
| **Usage** | `/usage` | Available and used credits. See [Credits](../self-hosting/credits.md). |
| **MCP** | `/mcp` | Create and revoke MCP bearer tokens and see the MCP endpoint. See [MCP setup](../mcp/setup.md). |
| **API** | `/api` | Create and revoke API keys and see the API base URL. See [API](../api/index.md). |
| **CLI** | `/cli` | Install and set up the command-line client. See [CLI](../cli/index.md). |
| **Docs** | `/docs` | Links to this documentation. |

## What belongs in the console

The console is for analysis and decorated results:

- AI Visibility results and prompt performance;
- Content Intelligence reports;
- full saved runs, whether they started in the console, MCP or the API;
- drilldowns into prompt responses, citations, the searches behind each
  answer, recommendations and scores.

## What belongs in Activity

The console is not the request log. **Activity logs** covers:

- request volume;
- credit usage;
- which access path started each request: console, MCP, API, CLI or the
  scheduler;
- the latest operational events.

## Quick runs

Quick runs are the console's shortcut to the same actions that MCP and the API
offer. They use the same credits and appear in the same results and Activity.
