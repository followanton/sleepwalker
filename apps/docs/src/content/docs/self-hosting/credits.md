---
title: Credits
description: How a self-hosted Sleepwalker instance meters usage in credits, the default grant, manual top-ups and credit enforcement.
---

Credits are a usage meter, not money. Your AI providers bill you for the model
calls. Sleepwalker records what each action costs in credits, so you can see
usage per account, and by default no account can use more credits than it
has. The open-source app has no payments, invoices or refunds. An
administrator adds credits with SQL.

## The default grant

Every new account gets a one-time grant of 1,000,000 credits. For one person
or a small team, that works like an unlimited balance. Credit
[enforcement](#enforcement) is on by default, so the balance is a hard limit:
once it runs out, actions that use credits fail with `402` until an
administrator adds more. On a shared or public instance, lower the grant.

Where to see the balance:

| Place | What it shows |
|---|---|
| Console, **Usage** (`/usage`) | Available and used credits. Very large balances show as Unlimited. |
| Console, **Activity logs** | Recent requests with their credits and status. See [Activity](../console/activity.md). |
| API | [`GET /v1/usage`](../api/usage/usage.md) and [`GET /v1/activity`](../api/usage/activity.md). |
| CLI | `sleepwalker credits`, `sleepwalker usage` and `sleepwalker activity list`. |

## Change the grant for new accounts

The grant comes from the single row in `public.instance_settings`. Run SQL as
a database administrator: in Supabase Studio's SQL editor
(`http://127.0.0.1:54323` on the local stack), or with `psql` and the database
URL from `supabase status`.

```sql
update public.instance_settings set signup_credit_grant = 5000 where id;
```

The new value applies to accounts created afterwards. Existing balances do not
change. `0` turns the grant off.

The same row also limits how many saved tests one user can keep:

```sql
update public.instance_settings set max_tests_per_user = 250 where id;
```

The default is 100, and `null` removes the limit. Creating a saved test beyond
the limit fails with `saved test limit reached`.

Signed-in users cannot read or change `instance_settings`. Only the service
role and database administrators can.

## Top up an account

Give an account more credits with `public.grant_admin_credits`. It takes the
user ID, the number of credits and an optional note, and returns the ID of the
new grant.

```sql
select public.grant_admin_credits(
  (select id from auth.users where email = 'person@example.com'),
  50000,
  'Manual top-up'
);
```

Grants add to the balance and appear in the credit ledger as
`billing.credits.admin_grant`. The note is stored with the grant so you can see
later why it was made.

## What uses credits

| Action | Credits |
|---|---:|
| 1 AI Visibility probe | the model's `credits_per_probe` |
| Page content serialization | 1 |
| Prompt suggestion batch | 1 |
| Trend discovery | 1 |
| Content score with supplied trends | 2 |
| Content score without supplied trends | 3 |
| Content Intelligence run, `score` depth | 3 |
| Content Intelligence run, `full` depth | 6 |

These never use credits: reading tests, runs, results, usage and activity;
status polling; and requests rejected before any work starts.

### AI Visibility model weights

Each AI Visibility model has its own number of credits per probe. The number
is a weight, not a price: heavier models use more credits per answer, roughly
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

A default probe on all four platforms costs 1 + 1 + 6 + 3 = 11 credits. Your
instance only offers the platforms whose provider key is set.
[List visibility models](../api/visibility/list-models.md) returns the exact
`credits_per_probe` for every model your instance offers, so estimate runs
from that endpoint.

## Enforcement

Credit enforcement is on by default, so every action that uses credits checks
the balance before any provider call.

AI Visibility runs always use the credit ledger:

- Creating a run reserves each probe's credits.
- A probe that returns a usable answer or citations settles its credits.
- A probe that fails without a usable result releases them.
- If the balance cannot fund every probe, the run queues the probes it can
  fund, in order, and skips the rest with the reason `insufficient_credits`.
  If it cannot fund any probe, the request fails with `402`.

Serialization, prompt suggestions, trend discovery, content scoring, direct
Content Intelligence runs and saved test runs (manual and scheduled) reserve
their credits before they start, settle them when they produce a result and
release them when they do not. A request the balance cannot cover fails with
`402` before any work starts. A scheduled run the balance cannot cover is
skipped and tried again on a later scheduler tick.

Two settings turn enforcement off for those actions, for example on a private
instance where the balance should only be a meter. With them off, any account
can spend on your provider keys without limit, so leave them on for any
instance other people can use.

| Setting | When `false` |
|---|---|
| `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` | Serialization, prompt suggestions, trend discovery, content scoring and manual saved test runs run without a balance check and record no usage event. The `billing` block of a one-off action still shows the estimated cost, with `credits_enforced: false`. Scheduled saved test runs only need a balance above 0 and record no usage event either. |
| `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` | Direct Content Intelligence runs run without a balance check. Each records its estimated cost as a usage event with the status `estimated`, which does not change the balance. |

## Credit lifecycle

| State | Meaning |
|---|---|
| `estimated` | Only with `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT=false`: a direct Content Intelligence run recorded its expected cost without reserving credits. |
| `reserved` | Credits were held before queued work started. |
| `settled` | Credits were used for completed work. |
| `released` | Reserved credits were returned because the work did not run or did not produce a usable result. |
| `failed` | The action failed and no settled charge was recorded. |

Rules that hold across the console, API, MCP and CLI:

- Requests that fail validation do not use credits.
- Reserved credits for work that does not complete are released, not settled.
- [Cancelling a visibility run](../api/visibility/cancel-run.md) releases the
  reserved credits of every probe that has not started. Probes already running
  finish and settle normally.
- Saved test runs, manual or scheduled, follow the same reserve, settle and
  release steps. A saved test outside the
  [run limits](../reference/limits.md#saved-tests) fails before any of them and
  uses no credits.

The credit ledger and the usage events behind these states are listed in
[Enums](../reference/enums.md#credit-ledger-statuses). MCP tools return the
same information in a `billing` block. See [MCP credits](../mcp/reference/credits.md).
