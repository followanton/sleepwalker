---
title: Credits
description: How a self-hosted Sleepwalker instance meters usage in credits, the default grant, manual top-ups and credit enforcement.
---

Credits are a usage meter, not money. Your AI providers bill you for the model
calls. Sleepwalker records what each action costs in credits, so you can see
usage per account and, if you want, cap it. The open-source app has no
payments, invoices or refunds. An administrator adds credits with SQL.

## The default grant

Every new account gets a one-time grant of 1,000,000 credits. For one person
or a small team, that works like an unlimited balance. On a shared or public
instance, lower it.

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

### AI Visibility model prices

Each AI Visibility model has its own price per probe, set by what the model
costs to run. Each platform has one default model, used when a run does not
name one. The catalog in this release:

| Platform | Model | Tier | Credits per probe |
|---|---|---|---:|
| Perplexity | Sonar (default) | standard | 1 |
| ChatGPT (`openai`) | GPT-6 Luna (default) | standard | 1 |
| ChatGPT (`openai`) | GPT-5.4 mini | prior | 1 |
| ChatGPT (`openai`) | GPT-5.6 Terra | prior | 6 |
| ChatGPT (`openai`) | GPT-6.1 Sol | latest | 6 |
| Grok | Grok 4.3 (default) | prior | 6 |
| Grok | Grok 4.7 | latest | 15 |
| Gemini | Gemini 3.8 Flash (default) | standard | 3 |
| Gemini | Gemini 3.5 Flash Lite | lite | 1 |
| Gemini | Gemini 3.6 Flash | prior | 2 |
| Gemini | Gemini 4 Argon | latest | 4 |

A default probe on all four platforms costs 1 + 1 + 6 + 3 = 11 credits. Your
instance only offers the platforms whose provider key is set.
[List visibility models](../api/visibility/list-models.md) returns the exact
`credits_per_probe` for every model your instance offers, so price runs from
that endpoint.

## Enforcement

AI Visibility runs always use the credit ledger:

- Creating a run reserves each probe's price.
- A probe that returns a usable answer or citations settles its credits.
- A probe that fails without a usable result releases them.
- If the balance cannot fund every probe, the run queues the probes it can
  fund, in order, and skips the rest with the reason `insufficient_credits`.
  If it cannot fund any probe, the request fails with `402`.

Everything else runs without a balance check by default and records its
estimated cost as a usage event with the status `estimated`. Two settings
change that:

| Setting | When `true` |
|---|---|
| `ENABLE_ONE_OFF_ACTION_CREDIT_ENFORCEMENT` | Serialization, prompt suggestions, trend discovery, content scoring and saved test runs (manual and scheduled) check the balance, reserve credits before they start, settle them on success and release them on failure. A request the balance cannot fund fails with `402`. |
| `ENABLE_CONTENT_RUN_CREDIT_ENFORCEMENT` | Direct Content Intelligence runs check the balance and reserve credits when they are created. A request the balance cannot fund fails with `402`. |

Turn both on when you want the balance to be a hard limit for every action,
for example on a shared instance with a smaller grant.

## Credit lifecycle

| State | Meaning |
|---|---|
| `estimated` | The expected cost was recorded without reserving credits. |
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
  release steps when enforcement is on.

The credit ledger and the usage events behind these states are listed in
[Enums](../reference/enums.md#credit-ledger-statuses). MCP tools return the
same information in a `billing` block. See [MCP credits](../mcp/reference/credits.md).
