---
title: AI Visibility
description: How Sleepwalker measures whether AI platforms name your brand and cite your page.
---

AI Visibility asks AI platforms the questions your customers ask. It then
checks whether the answers name your brand or cite your page.

It asks through the official API of each company, with web search turned on. The
ChatGPT, Perplexity, Grok and Gemini apps can answer the same question
differently.

## Probes

The unit of work is a probe: one prompt sent to one platform, for one target
entity in one market.

```text
prompt + platform + target entity + market = 1 probe
```

The target entity is the brand, product or company to look for. The market is a
language and a country, for example `en` and `US`.

Two prompts on Perplexity and ChatGPT are four probes. Your engine runs the
platforms whose provider key is set. See
[Configuration](../self-hosting/configuration.md#ai-provider-keys).

## Runs

A run is a group of probes with one summary. There are two ways to start one:

| | Direct run | Saved test |
|---|---|---|
| Use it for | A single check. | A check that you repeat, with a schedule and alerts. |
| MCP | `create_sleepwalker_visibility_run` | `create_sleepwalker_test` with a schedule |
| CLI | `sleepwalker visibility run` | `sleepwalker tests create`, then `sleepwalker tests run` or a schedule |
| API | [Create visibility run](../api/visibility/create-run.md) | [Saved tests API](../api/tests/index.md) |

A direct run is queued, and the worker runs its probes in small batches. Read
the status until the run has finished. [Saved tests](saved-tests.md) has the
details of repeated checks.

## What Sleepwalker records

- The full answer to every prompt on every platform.
- Whether the answer names your brand, your page or your site.
- The pages the answer cites, and whether yours is one of them.
- The same for up to 10 competitors.
- The web searches each platform reported before it answered. See
  [Search traces](#search-traces).
- Probes that failed. They do not lower the mention rate.

The mention rate is the share of answers that mention you, in percent.
[Get visibility run](../api/visibility/get-run.md#summary-fields) explains every
number, and [Score bands](../reference/enums.md#score-bands) says which rate is
strong or weak.

Read long answers one at a time. The MCP server has a tool for that, and the CLI
has `sleepwalker visibility status <run_id> --results --answer <n>`.

## Search traces

Before an AI platform answers, it can search the web. The searches show how the
platform understood the prompt: what it looked for, in its own words, and which
pages came back. Sleepwalker records them with each answer as `search_trace`.

```json
{
  "version": 1,
  "status": "reported",
  "searches": [
    {
      "queries": ["best waterproof hiking jackets 2026", "acme outdoor jacket review"],
      "sources": [
        {"url": "https://www.example.net/hiking-jackets", "title": "The best hiking jackets"}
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

A probe costs as many credits as its model. The default models cost 1 credit for
Perplexity and ChatGPT, 3 for Gemini and 6 for Grok. A run costs the sum of its
probes.

```text
100 prompts x 4 platforms, all default models = 100 x (1 + 1 + 3 + 6) = 1,100 credits
```

[List visibility models](../api/visibility/list-models.md) returns the exact
numbers of your engine.

A direct run reserves the credits of a probe when it queues it. A probe that
fails without a usable answer gives its credits back. A run of a saved test has
one price for all its probes. It gives its credits back only when it ends with
the status `fail`.

If a direct run turns out bigger than intended,
[cancel it](../api/visibility/cancel-run.md). Probes that have not started give
their credits back, and finished answers stay available. See
[Credits](../self-hosting/credits.md).
