---
title: MCP credits
description: Credit costs and billing metadata for Sleepwalker MCP tools.
---

MCP tools use the same credits as the console, the API and the CLI. Read tools
do not use credits. Action tools return billing metadata.

On a self-hosted instance, credits are a usage meter and, by default, a hard
limit: an action the balance cannot cover fails before it starts. See
[Credits](../../self-hosting/credits.md) for the default grant and how an
administrator adds credits.

## Credit costs

| MCP action | Credits |
|---|---:|
| `serialize_sleepwalker_page_content` | 1 |
| `suggest_sleepwalker_visibility_prompts` | 1 |
| `discover_sleepwalker_content_trends` | 1 |
| `score_sleepwalker_content` with supplied trends | 2 |
| `score_sleepwalker_content` without supplied trends | 3 |
| `create_sleepwalker_visibility_run` | the sum of each queued probe's `credits_per_probe` |
| `create_sleepwalker_content_run` with `analysis_depth: score` | 3 |
| `create_sleepwalker_content_run` with `analysis_depth: full` | 6 |

Every visibility probe uses its model's `credits_per_probe`. That number is a
weight, not a price: heavier models use more credits per answer, roughly
following what the provider charges for them. The platform defaults are 1
credit for Perplexity and ChatGPT, 3 for Gemini and 6 for Grok. Call
`list_sleepwalker_visibility_models` for each model's `credits_per_probe`.

## Billing metadata

Action tools include a `billing` block or matching credit fields:

Credit enforcement is on by default, so the block shows the reservation and its outcome:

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

On an instance with `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT=false`, one-off
actions only report an estimate. Their block has `credits_enforced: false` and
no reservation fields:

```json
{
  "billing": {
    "billable": true,
    "credit_action": "pages.content.serialize",
    "estimated_credits": "1.00",
    "credits_enforced": false,
    "reason": "content_serialization_completed"
  }
}
```

`billable: false` means the action did no billable work, for example because
the page was blocked or empty. `reason` names the outcome. See
[Enforcement](../../self-hosting/credits.md#enforcement).

## Lifecycle

| State | Meaning |
|---|---|
| `estimated` | Credit enforcement is off: Sleepwalker reported or recorded the expected cost without reserving credits. |
| `reserved` | Credits were held before work started. |
| `settled` | Credits were used after the work succeeded. |
| `released` | Reserved credits were returned because the work did not complete. |

See [Credits](../../self-hosting/credits.md#credit-lifecycle) for the shared
lifecycle.

## Failures

Work that is rejected before it starts does not use credits.

For AI Visibility, a probe settles only when it returns a usable answer or
citations. A probe that fails without a usable result releases its reserved
credits.

If work starts and then cannot complete, the response and the Activity entry
show whether credits were settled or released.

## Partial AI Visibility runs

If a visibility run asks for more probes than the account can fund, Sleepwalker
queues the funded probes and marks the rest as skipped. The funded probes stay
available, and the skipped probes show as not run because of insufficient
credits.

## Adding credits

There is no purchase flow. An administrator adds credits with
`public.grant_admin_credits`. See [Top up an account](../../self-hosting/credits.md#top-up-an-account).
