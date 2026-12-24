---
title: Core concepts
description: The main ideas behind Sleepwalker, from runs, probes and saved tests to credits and scopes.
---

## One engine, three access paths

Sleepwalker has one engine. You reach it through MCP, the API and the CLI. They
are three ways to start and read the same work: a run that an agent starts can
be read with the CLI, and the other way around.

Before the engine does any work, it checks the key or token, its scopes, the
address of the page and the credits.

[Local mode](mcp/local.md) is the exception. It runs the MCP server alone on your
computer, without accounts, credits or saved tests.

## Run

A run is a job whose result Sleepwalker keeps. Runs work in the background: you
create one, then read its status until it has finished.

There are two types. An [AI Visibility](workflows/ai-visibility.md) run asks AI
platforms your prompts. A
[Content Intelligence](workflows/content-intelligence.md) run scores a page.

## Probe

A probe is one prompt sent to one platform, for one target in one market.

```text
1 prompt x 1 platform x 1 market x 1 target = 1 probe
```

A run with 3 prompts on 4 platforms has 12 probes. For each probe, Sleepwalker
keeps the full answer, the citations and the web searches that the platform
reported. It also records where the target appeared: in the text of the answer,
in the address of a cited page or on a cited site. Being cited is a stronger
signal than a passing mention.

## Target

The target is what Sleepwalker looks for: a brand, product or company, together
with its page. The market is a language and a country, such as `en` and `US`.

## Platform

A platform is an AI assistant that Sleepwalker can ask: ChatGPT (`openai`),
Perplexity (`perplexity`), Grok (`grok`) or Gemini (`gemini`). Your engine offers
the platforms whose provider key you set. It asks through the API of the
provider, so the app of the same name can answer differently. Each platform has a
default model, and you can choose another one. See
[List visibility models](api/visibility/list-models.md).

## Mention rate

The mention rate is the share of answers that mention the target or cite its
site, in percent. It is the main number of an AI Visibility run. Answers that
failed do not count.

## Saved test

A saved test keeps the settings of a check. It runs when you start it, or on a
schedule every day or every week. Sleepwalker keeps the result of each run,
compares it with the run before and can send an email when the result gets worse.
See [Saved tests](workflows/saved-tests.md).

## Action

An action is one piece of work that the engine does for you. Four actions return
their result at once, and Sleepwalker does not keep it: serialize a page, suggest
prompts, discover trends and score content. The actions that create a run keep
the result, so you can read it again later. [Actions](reference/actions.md) lists
them all.

## Credit

Credits measure work and limit it. Every action has a price in credits, and the
engine refuses work that the balance of the account cannot cover. Credits are
not money: your AI providers bill you for the calls.

- Reading lists, statuses and results is free.
- Work that fails gives its credits back. The
  [credit lifecycle](self-hosting/credits.md#credit-lifecycle) has the details.
- MCP, the API and the CLI use the same balance.

A new account starts with 1,000,000 credits. Give it fewer when you want a
spending limit. See [Credits](self-hosting/credits.md).

## Account

An account owns its tests, runs, keys, tokens and credits. `manage.py setup`
creates the first one, which is enough for one person or team. With more
accounts, you keep the data and the balance of several people or customers
apart. See [Administration](self-hosting/administration.md#accounts).

## Scope

API keys and MCP tokens carry scopes, which decide what they can do. A read-only
key can read tests, runs and results. Other scopes let a key start work or
change saved tests. See [Scopes](reference/scopes.md).
