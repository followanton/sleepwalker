---
title: Credits
description: How the credit balance limits spending on a self-hosted Sleepwalker server, what each action costs, and how to add credits.
---

Every action in Sleepwalker has a price in credits, and every account has a
balance. Work that the balance cannot cover is refused before it calls an AI
provider, so the balance works as a spending limit.

Credits are not money. Your AI providers bill you for the model calls, and
Sleepwalker has no payments, invoices or refunds. Set a spending limit with each
provider as well.

## The balance

A new account starts with 1,000,000 credits. For one person or a small team,
that is practically no limit. To start with a limit that matters, give a number
when you create the account:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py setup --credits 500
```

`accounts create --credits` does the same for further accounts.
[Configuration](configuration.md#settings-in-the-database) shows how to change
the default.

These show the balance:

| Place | What it shows |
|---|---|
| Admin command | `manage.py credits show` shows the balance and the credits used, and `manage.py accounts list` the balance of every account. |
| API | [`GET /v1/usage`](../api/usage/usage.md), and [`GET /v1/activity`](../api/usage/activity.md) for the credits of recent requests. |
| CLI | `sleepwalker credits`, `sleepwalker usage` and `sleepwalker activity list`. |

## Top up an account

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine \
  python manage.py credits add 500 --note "Top-up for January"
```

The credits are added to the balance. With several accounts, name one with
`--account` and its email address or ID. The credit ledger keeps the entry as
`billing.credits.admin_grant`, with your note.

There is no command that takes credits away, so add amounts you are ready to
spend. To stop an account, [suspend it](administration.md#change-an-account).

## What uses credits

| Action | Credits |
|---|---:|
| 1 AI Visibility probe (one prompt on one platform) | the model's `credits_per_probe` |
| Page content serialization | 1 |
| Prompt suggestion batch | 1 |
| Trend discovery | 1 |
| Content score with supplied trends | 2 |
| Content score without supplied trends | 3 |
| Content Intelligence run, `score` depth | 3 |
| Content Intelligence run, `full` depth | 6 |

Saved tests cost the same on every run. A saved AI Visibility test uses the
credits of its probes: 10 prompts on two platforms with 1 credit per probe are
20 credits. A saved Content Intelligence test uses 3 credits when it runs on its
schedule, at `score` depth, and 6 when you start it yourself, at `full` depth.

These never use credits: creating, changing and deleting saved tests; reading
tests, runs, results, usage and activity; status checks; and requests that are
refused before any work starts.

### AI Visibility model weights

Each AI Visibility model has its own number of credits per probe. The number is
a weight, not a price: heavier models use more credits per answer, roughly
following what the provider charges for them. Each platform has one default
model, used when a run does not name one. The catalog in this release:

| Platform | Model | Tier | Credits per probe |
|---|---|---|---:|
| Perplexity | Sonar (default) | standard | 1 |
| ChatGPT (`openai`) | GPT-6 Luna (default) | standard | 1 |
| ChatGPT (`openai`) | GPT-6.2 Sol | latest | 6 |
| ChatGPT (`openai`) | GPT-6.1 Sol | prior | 6 |
| ChatGPT (`openai`) | GPT-6.1 Terra | standard | 3 |
| ChatGPT (`openai`) | GPT-5.6 Terra | prior | 6 |
| ChatGPT (`openai`) | GPT-5.4 mini | prior | 1 |
| Grok | Grok 4.3 (default) | prior | 6 |
| Grok | Grok 4.7 | latest | 15 |
| Gemini | Gemini 3.8 Flash (default) | standard | 3 |
| Gemini | Gemini 3.5 Flash Lite | lite | 1 |
| Gemini | Gemini 3.6 Flash | prior | 2 |
| Gemini | Gemini 4 Argon | latest | 4 |

One prompt on all four platforms costs 1 + 1 + 6 + 3 = 11 credits with the
default models. Your server offers only the platforms whose provider key is set.
[List visibility models](../api/visibility/list-models.md) returns the exact
`credits_per_probe` of every model your server offers, so estimate runs from
that endpoint.

## Enforcement

Credit enforcement is on by default: every action that uses credits checks the
balance before any provider call.

AI Visibility runs always use the credit ledger:

- Creating a run reserves the credits of each probe.
- A probe that returns a usable answer or citations settles its credits.
- A probe that fails without a usable result releases them.
- If the balance cannot fund every probe, the run queues the probes it can fund,
  in order, and skips the rest with the reason `insufficient_credits`. If it
  cannot fund any probe, the request fails with `402`.

Serialization, prompt suggestions, trend discovery, content scoring, Content
Intelligence runs and saved test runs reserve their credits before they start.
They settle them when they produce a result and release them when they do not. A
request the balance cannot cover fails with `402` before any work starts. A
scheduled run the balance cannot cover is skipped and tried again on a later
scheduler tick.

Two settings turn enforcement off for those actions, for a server where the
balance should only count usage. An account can then spend on your provider keys
without limit, so leave them on when other people or programs use the server.

| Setting | When `false` |
|---|---|
| `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` | Serialization, prompt suggestions, trend discovery, content scoring and saved test runs that you start yourself run without a balance check and record no usage event. The `billing` block of a one-off action still shows the estimated cost, with `credits_enforced: false`. Scheduled saved test runs only need a balance above 0 and record no usage event either. |
| `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` | Direct Content Intelligence runs run without a balance check. Each records its estimated cost as a usage event with the status `estimated`, which does not change the balance. |

## Credit lifecycle

| State | Meaning |
|---|---|
| `estimated` | Only with `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT=false`: a direct Content Intelligence run recorded its expected cost without reserving credits. |
| `reserved` | Credits were held before queued work started. |
| `settled` | Credits were used for completed work. |
| `released` | Reserved credits were returned because the work did not run or did not produce a usable result. |
| `failed` | The action failed and no settled charge was recorded. |

Rules that hold for the API, MCP and the CLI:

- Requests that fail validation do not use credits.
- Reserved credits for work that does not complete are released, not settled.
  If the engine was stopped in the middle of an action, that happens about six
  hours later.
- [Cancelling a visibility run](../api/visibility/cancel-run.md) releases the
  reserved credits of every probe that has not started. Probes that are already
  running finish and settle normally.
- Saved test runs, manual or scheduled, follow the same reserve, settle and
  release steps. A saved test outside the [run
  limits](../reference/limits.md#saved-tests) fails before any of them and uses
  no credits.

[Enums](../reference/enums.md#credit-ledger-statuses) lists the credit ledger
and the usage events behind these states. MCP tools return the same information
in a `billing` block. See [MCP credits](../mcp/reference/credits.md).
