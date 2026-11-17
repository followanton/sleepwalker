---
title: Actions
description: Sleepwalker action names and what each one does.
---

These are the action names recorded in action decisions, usage events and
billing metadata. The console, the API, MCP and the CLI all use the same names.

| Action | Purpose | Uses credits |
|---|---|---|
| `pages.content.serialize` | Normalize page content into bounded chunks. | Yes |
| `visibility.prompts.suggest` | Generate AI Visibility prompt ideas. | Yes |
| `visibility.runs.create` | Queue AI Visibility probes. | Yes |
| `content_intelligence.trends.discover` | Discover relevant content and market trends. | Yes |
| `content_intelligence.content.score` | Score page coverage and return recommendations. | Yes |
| `content_intelligence.runs.create` | Queue a saved Content Intelligence run. | Yes |

Credit grants appear in the credit ledger as `billing.credits.signup_grant` and
`billing.credits.admin_grant`.

Read endpoints need `tests:read` or `runs:read`. They do not record action
names such as `tests.list` or `usage.read`, and they do not use credits.

## Design rule

The action name describes the work, not the transport.
`content_intelligence.runs.create` means the same thing whether the caller is
MCP, the API, the console or the CLI.
