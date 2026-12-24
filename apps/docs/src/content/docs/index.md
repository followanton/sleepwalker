---
title: Overview
description: Sleepwalker is an open-source app for AI Visibility and Content Intelligence that you run with your own AI provider keys.
---

Sleepwalker shows how AI assistants talk about a brand and what content needs to
change. It asks ChatGPT, Perplexity, Grok and Gemini your questions and checks
whether the answers mention and cite you. It also scores how well a page covers
what people ask.

You run it yourself, with your own AI provider keys. It has no web interface:
you use it from an MCP client, over HTTP or on the command line.

## Two ways to run it

| | [Local mode](mcp/local.md) | [Full app](self-hosting/index.md) |
|---|---|---|
| What runs | Your MCP client starts the MCP server on your computer. | Docker Compose runs the MCP server, the HTTP API and a worker on your computer or your server. |
| What you need | An MCP client and provider keys. No Docker, database or account. | Docker and provider keys. The database comes with it, or you use your own PostgreSQL. |
| Where results are | In a file on your computer. | In the database. |
| What you can do | Run checks and read their results with 15 of the 22 MCP tools. | Use all tools. Add tests that run every day or week, email alerts, the API and the CLI, and access for other people and programs. |

## Start here

| Step | Page |
|---|---|
| Use Sleepwalker from your MCP client, without Docker | [Local mode](mcp/local.md) |
| Install the full app | [Self-hosting](self-hosting/index.md) |
| Run your first checks | [First steps](quickstart.md) |
| Learn the vocabulary | [Core concepts](core-concepts.md) |

## Access paths

The full app has three access paths. They use the same engine and the same
results: a run that an agent starts shows up in the API and the CLI too.

| Path | Use it when |
|---|---|
| [MCP](mcp/index.md) | An AI agent should run checks, set up tests and read results. |
| [CLI](cli/index.md) | You work in a terminal, or want checks in a script or a CI job. |
| [API](api/index.md) | Your own program should use Sleepwalker. |

## Workflows

| Workflow | What it does |
|---|---|
| [AI Visibility](workflows/ai-visibility.md) | Sends prompts to AI platforms and records mentions, citations, competitors and full answers. |
| [Content Intelligence](workflows/content-intelligence.md) | Scores a page against what people ask about its topic and recommends changes. |
| [Saved tests](workflows/saved-tests.md) | Repeats a check every day or week. It can email you when a mention rate falls or a score is too low. |
| [Page serialization](workflows/serialization.md) | Turns a public page into clean, structured text. |

Reading results is free. Work that reads a page or asks an AI provider uses
[credits](self-hosting/credits.md). They are a spending limit that you set, not
a payment.

## Try it without an engine

One CLI command runs entirely on your machine, without an engine, an account or
credits. It turns a public page into Markdown files that AI agents can read:

```bash
npx -y @sleepwalkerai/cli okf export https://www.example.com
```

See [OKF export](cli/index.md#okf-export).

## What to read next

| Page | Use it for |
|---|---|
| [Administration](self-hosting/administration.md) | API keys, MCP tokens, credits and accounts with one command. |
| [Configuration](self-hosting/configuration.md) | Every environment variable, with defaults. |
| [Security](self-hosting/security.md) | Secrets, what to expose, HTTPS and MCP OAuth. |
| [MCP setup](mcp/setup.md) | Connect an MCP client with a token or OAuth. |
| [API reference](api/index.md) | Endpoints, authentication and errors. |
| [Guides](guides/agent-walkthrough.md) | An agent walkthrough, a cookbook and example outputs. |
