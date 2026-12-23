---
title: Content Intelligence
description: How Sleepwalker scores the content of a page and what its recommendations are based on.
---

Content Intelligence checks whether a page answers what people ask AI search
engines about its topic. It returns a score from 0 to 100, what is missing and
up to three recommendations.

## Steps

| Step | What it does | Provider |
|---|---|---|
| Serialization | Turns the page into [normalized text](serialization.md). | None |
| Trend discovery | Finds the industry of the page and up to five current trends. | Perplexity |
| Scoring | Scores how completely the page covers its topic and how current it is. | OpenAI |
| Prompt suggestions | Writes prompts the page could answer in AI search. | OpenAI |
| Prompt satisfaction | Checks what the page lacks to answer each prompt. | Perplexity |
| Recommendations | Combines the gaps from scoring and prompts into final recommendations. | OpenAI |

Your engine needs `OPENAI_API_KEY` and `PERPLEXITY_API_KEY`.

[Get content run](../api/content-intelligence/get-run.md#result-fields) explains
every field of the result.

## Score and full depth

| Depth | Steps | Credits |
|---|---|---:|
| `score` | Serialization, trend discovery and scoring. The recommendations come from the score. | 3 |
| `full` | All steps. | 6 |

You choose the depth of a direct run. A saved test uses `full` when you start it
yourself and `score` when the schedule starts it.

## Ways to run it

- **Direct run:** `create_sleepwalker_content_run` in an MCP client,
  `sleepwalker ci run` in the CLI or
  [Create content run](../api/content-intelligence/create-run.md) in the API.
  The worker analyzes the page, and you read the status until the run has
  finished.
- **Saved test:** repeats the check and compares each run with the one before.
  See [Saved tests](saved-tests.md).
- **Single step:** [Discover trends](../api/content-intelligence/discover-trends.md)
  and [Score content](../api/content-intelligence/score-content.md) return their
  result at once and store nothing.

## Pages that cannot be read

Some pages refuse automated requests or show a bot challenge. A run then ends
without a score and gives its credits back. The status of a saved test is then
`denied`, or `site_error` when the server of the page returned an error.

If the AI provider does not answer or gives no usable score, the run fails and
gives its credits back as well.

## Credits

| Action | Credits |
|---|---:|
| Discover trends | 1 |
| Score content with trends that you send | 2 |
| Score content without trends | 3 |
| Run with `score` depth | 3 |
| Run with `full` depth | 6 |

See [Credits](../self-hosting/credits.md) for when they are reserved and used.
