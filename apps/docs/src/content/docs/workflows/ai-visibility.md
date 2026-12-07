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
- The web searches each platform reported before it answered. See
  [Search traces](#search-traces).
- Results per platform.
- A summary for the whole run.

Large answers are fetched one at a time through drilldown endpoints and tools
instead of one large payload.

## Search traces

Before an AI platform answers, it can search the web. The searches show how the
platform read the prompt: what it looked for, in its own words, and which pages
came back. Sleepwalker records them with each answer as `search_trace`.

```json
{
  "version": 1,
  "status": "reported",
  "searches": [
    {
      "queries": ["best waterproof hiking jackets 2026", "acme outdoor jacket review"],
      "sources": [
        {"url": "https://reviews.example/hiking-jackets", "title": "The best hiking jackets"}
      ]
    }
  ],
  "opened_pages": [],
  "search_count": 1,
  "query_count": 2,
  "source_count": 1,
  "opened_page_count": 0,
  "sources_reported": true,
  "truncated": false
}
```

| Field | Meaning |
|---|---|
| `status` | What the platform reported. See the next table. |
| `searches` | The searches in the platform's order. Each one groups the queries the platform ran together with the pages that search returned. It does not say which query found which page. |
| `sources` | Pages a search returned, with a title when the platform gives one. They can include pages the answer does not cite. The answer's citations stay in `citations`. |
| `opened_pages` | Pages the model opened directly. Only ChatGPT reports these. |
| `search_count`, `query_count`, `source_count`, `opened_page_count` | Everything the platform reported: its searches, the queries of each search, the distinct pages of all searches and the distinct pages it opened. |
| `sources_reported` | `false` when the platform reported queries but not the pages they returned. |
| `truncated` | `true` when something was left out of the lists. A trace keeps at most 20 searches, 50 queries, 100 pages and 20 opened pages, and leaves out addresses longer than 2,048 characters. The counts include what was left out. |

| Status | Meaning |
|---|---|
| `reported` | The platform reported at least one search. |
| `no_searches` | The answer shows that no search ran. |
| `not_reported` | The platform searched but did not report what it searched for. |
| `off` | Recording is turned off. This applies only to Gemini, see below. |

Queries longer than 400 characters and titles longer than 300 are shortened,
and control and text direction characters are removed.

A result has no `search_trace`, or `null`, when the call to the platform failed
or the answer was recorded before Sleepwalker kept search traces.

What each platform reports:

| Platform | Queries | Pages |
|---|---|---|
| ChatGPT | Yes | Yes, and the pages it opened |
| Perplexity | Yes | Yes, with titles |
| Grok | Yes | Yes |
| Gemini | Only with `GEMINI_SEARCH_TRACE=true` | Only with `GEMINI_SEARCH_TRACE=true` |

Gemini's searches are recorded only when you set `GEMINI_SEARCH_TRACE=true`
for the engine, or for the MCP server in [local mode](../mcp/local.md).
Read Google's [Gemini API terms](https://ai.google.dev/gemini-api/terms)
before you turn it on. A Gemini trace has one search, because Gemini reports
its queries and its pages as two separate lists.

Search traces add no provider calls and change no metric. Mention rates and
citation mentions still read only the answer and its citations, so a page that
a search returned but the answer did not cite is not a citation mention.

## Credits

```text
1 probe = that model's credits_per_probe
```

Each model uses its own number of credits per probe. The defaults are 1 credit
for Perplexity and ChatGPT, 3 for Gemini and 6 for Grok. A run uses the sum of
its probes' credits. [List visibility models](../api/visibility/list-models.md)
returns the exact numbers on your instance.

```text
100 prompts x 4 platforms, all default models = 100 x (1 + 1 + 3 + 6) = 1,100 credits
```

Credits are reserved when a probe is queued. If a probe fails without a usable
answer or citations, its reserved credits are released.

If a run turns out bigger than intended, [cancel it](../api/visibility/cancel-run.md):
probes that have not started release their reserved credits, and completed
results stay available. See [Credits](../self-hosting/credits.md).
