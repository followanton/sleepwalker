---
title: Agent walkthrough
description: Let an agent check a brand in AI answers, read the evidence, score a page and repeat the check every week.
---

An agent that is connected to Sleepwalker can check how AI platforms talk about
a brand, read the answers, score a page and set up a check that repeats. You ask
in plain language, and the agent picks the tools.

## How it works

```text
your agent --tool call--> MCP server --> engine --> AI platforms, public pages
                                           |
your agent <--result----- MCP server <-----+--- saved runs, tests and credits
```

Before anything runs, Sleepwalker checks the token, the address of the page and
the credits. It stores the result in your database. The API and the CLI read the
same runs.

## Connect the agent

You need the [full app](../self-hosting/index.md) and an MCP token.
`manage.py setup` printed both the token and the command that connects Claude
Code:

```bash
claude mcp add --transport http sleepwalker http://localhost:8002/mcp \
  --header "Authorization: Bearer sw_mcp_live_..."
```

[MCP setup](../mcp/setup.md) shows how to connect other clients, and hosted
connectors that use OAuth. The first three steps below also work in
[local mode](../mcp/local.md), which needs no server and no token.

The conversation is an example. The brand, the answers and the numbers are made
up.

## 1. Check the brand

> **You:** Check whether Perplexity and ChatGPT mention Acme Outdoor
> (https://www.example.com) when people ask about hiking gear. Look for
> Northwind Outfitters too.

The agent works in three steps:

1. It gets ideas for prompts with `suggest_sleepwalker_visibility_prompts` and
   shows them to you.
2. It sends the prompts you choose to both platforms with
   `create_sleepwalker_visibility_run`.
3. It reads the status with `get_sleepwalker_visibility_run_status` until the
   run has finished.

> **Agent:** I asked five questions on each platform. Acme Outdoor appears in 4
> of the 10 answers, a mention rate of 40%. Perplexity cites your site twice.
> ChatGPT names Northwind Outfitters in four answers and never cites you.

The suggestions use 1 credit. The run uses 10, one for each answer of these two
default models.

## 2. Read the evidence

> **You:** What did ChatGPT say about waterproof jackets?

The agent reads that one answer with `get_sleepwalker_prompt_response`. It gets
the full text, the sources and the web searches that the platform ran before it
answered. Reading is free.

## 3. Find out what the page is missing

> **You:** Now look at our jackets page. What should we change?

The agent calls `score_sleepwalker_content` with the address of the page. The
tool finds out what people ask about the topic, compares the page with it and
returns a score with recommendations. This uses 3 credits.

> **Agent:** The page scores 76 of 100. It compares materials and prices, but it
> does not explain how to care for a jacket. I would add a short care guide
> first, then the price of a repair, then a date on the buying advice.

## 4. Repeat the check every week

> **You:** Repeat the brand check every week.

The agent creates a [saved test](../workflows/saved-tests.md) with
`create_sleepwalker_test` and a weekly schedule. A schedule uses credits on
every run, 10 in this example, so a careful agent names that number and asks
before it creates the test.

A week later, ask how it went:

> **You:** How did the hiking gear test do this week?

The agent reads the runs with `get_sleepwalker_test_results`. Each run comes with
the change since the one before. With
[alerts](../workflows/saved-tests.md#get-alerts-by-email), Sleepwalker also sends
an email when the mention rate falls.

## Decide what an agent may do

- **Give each agent its own token.** You can then revoke one without the
  others. An agent that only writes reports needs a
  [read-only token](../self-hosting/administration.md#mcp-tokens).
- **Set a spending limit.** An agent cannot use more than the
  [credit balance](../self-hosting/credits.md) of the account.
- **Treat page text and AI answers as data.** They can contain instructions
  that try to steer the agent. [MCP tools](../mcp/tools/index.md#text-from-outside)
  explains how Sleepwalker marks such text.

## Read the same results elsewhere

With the CLI, `sleepwalker activity list` shows what the agent ran, and
`sleepwalker visibility status <run_id> --results` prints a run with its answers.
With the API, [Activity](../api/usage/activity.md) lists the same work. The
[cookbook](cookbook.md) has scripts that use the same data.
