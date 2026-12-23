---
title: Enums
description: Allowed values for Sleepwalker API fields.
---

Use these values when you create saved tests and runs, filter lists or read
results.

## Supported platforms

Send these values in the `platforms` array of a saved test or an AI Visibility run, and in the `platform` field of a probe.

| Platform | `platform` value |
|---|---|
| Perplexity | `perplexity` |
| ChatGPT | `openai` |
| Grok | `grok` |
| Gemini | `gemini` |

Sleepwalker also accepts common names such as `ChatGPT`, `Perplexity AI` and `Google Gemini`, and stores the value from the table. A single run can target up to 4 platforms. See [Limits](limits.md).

Your engine only runs the platforms whose provider key is set: `OPENAI_API_KEY` for `openai`, `PERPLEXITY_API_KEY` for `perplexity`, `XAI_API_KEY` for `grok` and `GEMINI_API_KEY` for `gemini`. [List visibility models](../api/visibility/list-models.md) shows the platforms your engine offers.

## Saved test types

| Value | Meaning |
|---|---|
| `ai_citations` | AI Visibility: asks AI platforms your prompts and checks the answers for your brand and page. |
| `content_intelligence` | Content Intelligence: scores the content of a page. |

The MCP tools also accept `ai_visibility` for `ai_citations`. Answers always
say `ai_citations`.

## Saved test schedules

| Value | Meaning |
|---|---|
| `daily` | Runs again one day after the start of the last run. |
| `weekly` | Runs again seven days after the start of the last run. |
| `off` or `null` | No schedule. Answers show `null`. |

## Saved test statuses

A saved test shows how its last run ended. A stored run has the same values,
except `idle`.

| Status | Meaning |
|---|---|
| `idle` | The test has not run yet. |
| `running` | A run that an MCP client started waits or is in progress. |
| `completed` | The AI Visibility run finished. The mention rate shows the result. |
| `strong`, `good`, `average`, `weak`, `critical` | The Content Intelligence run finished. This is the band of its score. |
| `fail` | The run did not produce a result. |
| `denied` | The page refused the request (`401`, `403` or `429`), showed a bot challenge, or its address is not a public one. |
| `site_error` | The server of the page returned an error (`5xx`). |

## Content Intelligence depth

| Value | Meaning |
|---|---|
| `score` | Scores the page and recommends changes. Scheduled tests use it. |
| `full` | Also checks which AI prompts the page could answer and what is missing. Saved tests that you run yourself use it. |

## Score bands

A band names the range of an `overall_score`. AI Visibility and Content
Intelligence use the same names with different ranges:

| Band | AI Visibility | Content Intelligence |
|---|---|---|
| `Strong` | 75 to 100 | 85 to 100 |
| `Good` | 50 to 74 | 70 to 84 |
| `Average` | 25 to 49 | 55 to 69 |
| `Weak` | 10 to 24 | 40 to 54 |
| `Critical` | 0 to 9 | 0 to 39 |

A Content Intelligence run of a page that could not be read has the
`overall_band` `denied` or `site_error` and no score.

## AI Visibility run statuses

These are the statuses of direct runs.

| Status | Meaning |
|---|---|
| `queued` | Accepted and waiting to start. |
| `running` | Work has started. |
| `completed` | Every probe returned an answer. |
| `partially_completed` | Some probes returned an answer and some did not. |
| `cancelled` | The run was cancelled before any probe ran. |
| `failed` | No probe returned an answer. |

Create responses can also return `partially_queued` when only part of a requested AI Visibility run could be queued.

## Content Intelligence run statuses

These are the statuses of direct runs.

| Status | Meaning |
|---|---|
| `queued` | Accepted and waiting to start. |
| `running` | Work has started. |
| `completed` | The run finished. Check `overall_score`: it is `null` when the page could not be read. |
| `failed` | The analysis failed. `explanation` says why. |

## Probe statuses

| Status | Meaning |
|---|---|
| `queued` | The probe waits to run. |
| `running` | The probe is running. |
| `succeeded` | The platform returned an answer. |
| `errored` | The probe failed or took too long. |
| `cancelled` | The probe did not run. |

## Usage event statuses

| Status | Meaning |
|---|---|
| `estimated` | Usage was estimated without reserving credits. |
| `reserved` | Credits were reserved for queued work. |
| `settled` | Credits were consumed for completed billable work. |
| `released` | Reserved credits were released. |
| `failed` | The usage event failed without a settled charge. |

## Credit ledger statuses

| Status | Meaning |
|---|---|
| `posted` | The entry counts, for example credits you added. |
| `pending` | The reservation is open. |
| `settled` | The reservation was settled. |
| `released` | The reservation was released. |
| `void` | The entry no longer counts. |

## Language and country

| Field | Format | Example |
|---|---|---|
| `language` | ISO 639-1 language code | `en`, `nl`, `de` |
| `country` | ISO 3166-1 alpha-2 country code | `US`, `NL`, `DE` |

Upper and lower case do not matter. Direct actions and runs also understand the
English names of common languages and countries, such as `German`. Anything else
is refused with `422`. For German questions about the German market, for example,
use `de` with `DE`.
