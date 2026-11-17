---
title: Content Intelligence
description: Score a page for trend coverage, sufficiency and freshness, and get content recommendations.
---

Content Intelligence checks whether a page answers what people ask AI search
engines and answer engines about its topic.

## Steps

| Step | Purpose |
|---|---|
| Serialization | Turn the page into a normalized content view. |
| Trend discovery | Find relevant market and content trends. |
| Scoring | Score topical coverage, sufficiency and freshness. |
| Prompt satisfaction | Check how well the page satisfies generated user prompts. |
| Recommendation synthesis | Produce the final content recommendations. |

Trend discovery and prompt satisfaction use Perplexity. Scoring and
recommendations use OpenAI. Your instance needs `OPENAI_API_KEY` and
`PERPLEXITY_API_KEY` for the full workflow.

## Score and full depth

`score` is the fast path:

```text
serialize -> discover trends -> score -> recommendations from the score
```

`full` adds deeper synthesis:

```text
score + prompt suggestions + prompt satisfaction + final recommendation synthesis
```

A `full` Content Intelligence run creates the complete report shown in the
console. Single actions help when you only need one part of that report.

## Direct URL runs

Content Intelligence can run against any public URL through the API or MCP.
That creates a saved run without first creating a saved test in the console.

## Credits

| Action | Credits |
|---|---:|
| Discover trends | 1 |
| Score content with supplied trends | 2 |
| Score content without supplied trends | 3 |
| Content Intelligence run, `score` depth | 3 |
| Content Intelligence run, `full` depth | 6 |

See [Credits](../self-hosting/credits.md) for when these are reserved and when
they are only recorded as an estimate.
