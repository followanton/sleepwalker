---
title: AI Visibility
description: How Sleepwalker measures brand visibility across AI assistants with prompts, platforms and probes.
---

AI Visibility measures how AI systems answer prompts about a market, brand,
product, category or problem.

## Probes

The unit of AI Visibility work is a probe: one prompt sent to one platform and
market for one target entity.

```text
prompt + platform + market + target entity = 1 probe
```

A quick AI Visibility check in the console is a small set of probes.

Examples:

- One prompt on Perplexity for Acme Outdoor in the US market.
- The same prompt on ChatGPT, Perplexity, Gemini and Grok.
- 100 prompts on 4 platforms.

Your instance runs the platforms whose provider key is set. See
[Configuration](../self-hosting/configuration.md#ai-provider-keys).

## Runs

A run groups probes so Sleepwalker can queue them, run them and report on
them. The worker picks up queued probes in small batches.

## What Sleepwalker records

- Successful and failed probes.
- Brand mentions in the answer text.
- Citation mentions: the target's URL or domain in the cited sources.
- Source URLs.
- The answer for each prompt and platform.
- Results per platform.
- A summary for the whole run.

Large answers are fetched one at a time through drilldown endpoints and tools
instead of one large payload.

## Credits

```text
1 probe = that model's credits_per_probe
```

Each model has its own price per probe. The defaults are 1 credit for
Perplexity and ChatGPT, 3 for Gemini and 6 for Grok. A run's cost is the sum
of its probes' prices. [List visibility models](../api/visibility/list-models.md)
returns the exact prices on your instance.

```text
100 prompts x 4 platforms, all default models = 100 x (1 + 1 + 3 + 6) = 1,100 credits
```

Credits are reserved when a probe is queued. If a probe fails without a usable
answer or citations, its reserved credits are released.

If a run turns out bigger than intended, [cancel it](../api/visibility/cancel-run.md):
probes that have not started release their reserved credits, and completed
results stay available. See [Credits](../self-hosting/credits.md).
