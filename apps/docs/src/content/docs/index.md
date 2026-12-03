---
title: Overview
description: Sleepwalker is an open-source app for AI Visibility and Content Intelligence that you run with your own AI provider keys.
---

Sleepwalker measures how AI assistants answer questions about your market. It
checks whether ChatGPT, Perplexity, Grok and Gemini mention and cite your
brand, and it scores how well a page covers what people ask. You run it
yourself, with your own AI provider keys, and use it from a web console, an
HTTP API, an MCP server for agents and a command-line tool.

## Start here

| Step | Page |
|---|---|
| Use Sleepwalker from your MCP client, without Docker or a database | [Local mode](mcp/local.md) |
| Run your own instance | [Self-hosting](self-hosting/index.md) |
| Make your first requests | [Quickstart](quickstart.md) |
| Learn the vocabulary | [Core concepts](core-concepts.md) |

## Access paths

All four paths use the same engine, the same actions and the same results. A
run an agent starts through MCP shows up in the console and in the API.

| Path | Use it when |
|---|---|
| [Console](console/index.md) | You want to run checks by hand and review visual reports. |
| [MCP](mcp/index.md) | You want an agent to read reports or run Sleepwalker actions. |
| [API](api/index.md) | You want scripts, scheduled jobs or product integrations. |
| [CLI](cli/index.md) | You want terminal workflows and CI jobs. |

[Local mode](mcp/local.md) is the exception: it runs the MCP server on its
own, on your computer, and keeps its results in a local file.

## Workflows

| Workflow | What it does |
|---|---|
| [AI Visibility](workflows/ai-visibility.md) | Sends prompts to AI platforms and tracks mentions, citations, competitors and answers. |
| [Content Intelligence](workflows/content-intelligence.md) | Scores a page against relevant demand and returns concrete recommendations. |
| [Page serialization](workflows/serialization.md) | Extracts the normalized content view of a URL. |

Reads are free. Actions that call AI providers use credits, which work as a
usage meter on your own instance. See [Credits](self-hosting/credits.md).

## Try it without an instance

One CLI command runs entirely on your machine, without an instance, an account
or credits:

```bash
npx -y @sleepwalkerai/cli okf export https://www.example.com
```

It turns a public page into an agent-ready Markdown bundle. See
[OKF export](cli/index.md#okf-export).

## What to read next

| Page | Use it for |
|---|---|
| [Configuration](self-hosting/configuration.md) | Every environment variable, with defaults. |
| [Security](self-hosting/security.md) | Secrets, what to expose, HTTPS and MCP OAuth. |
| [API reference](api/index.md) | Endpoints, authentication, statuses and errors. |
| [MCP setup](mcp/setup.md) | Connect an MCP client with a bearer token or OAuth. |
| [Guides](guides/agent-walkthrough.md) | An agent walkthrough, a cookbook and example outputs. |
