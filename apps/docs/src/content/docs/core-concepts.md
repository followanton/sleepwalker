---
title: Core concepts
description: The main ideas behind Sleepwalker, from runs and probes to actions and credits.
---

## One engine, four access paths

Sleepwalker has one engine. You reach it through the console, the API, MCP and
the CLI. They are not four products: they are four ways to start and read the
same work. A run created by an agent can be reviewed in the console or read
through the API.

Every action takes the same path before it reaches the engine. Sleepwalker
checks the account, the key or token scope, the URL and the credits, then
queues the work and records the result.

## Run

A run is a saved job that you can open later. Runs can start from the
console, MCP, the API and the CLI. Persisted runs are asynchronous: you create
one, then poll its status until it is done.

## Probe

An AI Visibility probe is one prompt sent to one platform, in one market, for
one target.

```text
1 prompt x 1 platform x 1 market x 1 target = 1 probe
```

A run with 3 prompts on 4 platforms has 12 probes. For each probe, Sleepwalker
keeps the full answer, the citations, the web searches the platform reported
and where the target appeared: in the answer text, in a cited URL or in a
cited domain. Being cited is a stronger
signal than a passing mention.

## Target

A target is what Sleepwalker evaluates: the page, the brand or entity, the
market, the language and the prompt set.

## Platform

A platform is one AI answer surface: Perplexity (`perplexity`), ChatGPT
(`openai`), Grok (`grok`) or Gemini (`gemini`). Your instance offers the
platforms whose provider key is set. Each platform has a default model, and
some offer other models. See [List visibility models](api/visibility/list-models.md).

## Action

An action does one useful piece of work:

- serialize a page;
- suggest prompts;
- discover trends;
- score content;
- queue an AI Visibility run;
- queue a Content Intelligence run.

Use a single action when you need one result now. Use a run when you want a
saved report that you can open again.

## Credit

A credit is the unit Sleepwalker uses to meter work. On your own instance,
credits are a usage meter, not money: the AI providers bill you for the calls.

- Reads, lists and status polling are free.
- Actions that call AI providers have a credit cost.
- Work that cannot complete releases its reserved credits.
- Credits behave the same in the console, API, MCP and CLI.

New accounts get 1,000,000 credits by default. See [Credits](self-hosting/credits.md).

## Scope

API keys and MCP tokens carry scopes that decide what they can do. Read scopes
cover saved tests and runs. Action scopes allow work that uses credits. See
[Scopes](reference/scopes.md).
