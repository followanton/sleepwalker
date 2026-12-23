---
title: Actions
description: Sleepwalker action names and what each one does.
---

Usage events, credit ledger entries and `billing` blocks name the work they
belong to. The API, the MCP server and the CLI use the same names.

| Action | Purpose | Uses credits |
|---|---|---|
| `pages.content.serialize` | Normalize page content into bounded chunks. | Yes |
| `visibility.prompts.suggest` | Generate AI Visibility prompt ideas. | Yes |
| `visibility.runs.create` | Run prompts on AI platforms: a direct AI Visibility run or a run of a saved test. | Yes |
| `content_intelligence.trends.discover` | Discover relevant content and market trends. | Yes |
| `content_intelligence.content.score` | Score page coverage and return recommendations. | Yes |
| `content_intelligence.runs.create` | Analyze a page: a direct Content Intelligence run or a run of a saved test. | Yes |

Credits that you add to an account, with the setup command or with
`manage.py credits add`, appear in the credit ledger as
`billing.credits.admin_grant`.

Reading data and creating, changing or deleting saved tests does not use
credits and has no action name.

## Design rule

The action name describes the work, not the transport.
`content_intelligence.runs.create` means the same thing whether the caller is
an MCP client, a script or the scheduler.
