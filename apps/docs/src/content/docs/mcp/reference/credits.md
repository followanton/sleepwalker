---
title: MCP credits
description: What Sleepwalker's MCP tools use in credits, and how to read the billing block.
---

MCP tools use the credits of the account that the token belongs to. The API and
the CLI share the same balance. Credits meter the work and limit what an account
can spend. They are not money: your AI providers bill you directly.

By default, work that the balance cannot cover is refused before it starts. See
[Credits](../../self-hosting/credits.md#enforcement).

## Credit costs

| Tool | Credits |
|---|---:|
| `serialize_sleepwalker_page_content` | 1 |
| `suggest_sleepwalker_visibility_prompts` | 1 |
| `discover_sleepwalker_content_trends` | 1 |
| `score_sleepwalker_content` with trends | 2 |
| `score_sleepwalker_content` without trends | 3 |
| `create_sleepwalker_content_run` with `analysis_depth: score` | 3 |
| `create_sleepwalker_content_run` with `analysis_depth: full` | 6 |
| `create_sleepwalker_visibility_run` | The sum of `credits_per_probe` of all queued probes |

All other tools use no credits. That includes creating, changing and deleting
[saved tests](../tools/saved-tests.md#credits), but not their runs: every
scheduled run uses credits.

`credits_per_probe` depends on the model. The default models use 1 credit for
Perplexity and ChatGPT, 3 for Gemini and 6 for Grok.
`list_sleepwalker_visibility_models` shows the number for every model.

## Billing metadata

The tools that use credits return a `billing` block or credit fields:

```json
{
  "billing": {
    "billable": true,
    "credit_action": "pages.content.serialize",
    "estimated_credits": "1.00",
    "credits_enforced": true,
    "reason": "content_serialization_completed",
    "status": "settled",
    "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000006",
    "reserved_credits": "1.00",
    "settled_credits": "1.00",
    "released_credits": "0.00"
  }
}
```

`billable: false` means that the call used no credits, for example because the
site blocked the page. `reason` names the outcome.

A server with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false` only estimates
the credits of single page actions. Their block then has
`credits_enforced: false` and none of the fields from `status` on.

## Lifecycle

| State | Meaning |
|---|---|
| `reserved` | The credits are held while the work runs. |
| `settled` | The work was done, and the credits are used. |
| `released` | The work did not produce a result, and the credits went back to the account. |
| `estimated` | Enforcement is off, so the credits were only recorded. |

[Credit lifecycle](../../self-hosting/credits.md#credit-lifecycle) describes the
details, which are the same for the API and the CLI.

In an AI Visibility run, each probe settles on its own. A probe that fails
without a usable answer gives its credits back.

## When the balance is too low

A tool call that the balance cannot cover fails with `insufficient_credits` and
changes nothing. An AI Visibility run is an exception: the server queues the
probes that the balance covers and [skips the
others](../tools/visibility-runs.md#partial-queueing).

## Adding credits

Whoever runs the server adds credits with one command:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py credits add 500
```

See [Top up an account](../../self-hosting/credits.md#top-up-an-account).
