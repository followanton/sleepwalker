---
title: Get visibility run
description: Read status, probes, and optional results for a direct AI Visibility run by run ID.
---

Returns the status of one direct AI Visibility run and, on request, its probes
and complete results.

To read the results of a saved test, use
[Read results](../tests/runs.md) instead.

## Endpoint

```http
GET /v1/visibility/runs/{run_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
runs:read
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `run_id` | string | AI Visibility run UUID. |

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `include_probes` | boolean | No | Include one row per probe in `probes`. Defaults to `false`. |
| `include_results` | boolean | No | Include the answers in `ca_result`, and the probe rows. Defaults to `false`. |
| `results_offset` | integer | No | With `include_results`, skip this many answers. Defaults to `0`. |
| `results_limit` | integer | No | With `include_results`, return at most this many answers, 1 to 400. Leave it out for all of them. |

The answers of a large run can take several hundred kilobytes. `ca_result` says
how many answers there are (`results_total`), where this response starts
(`results_offset`) and how many it holds (`results_returned`). To read all of
them, add `results_returned` to your offset until you reach `results_total`.
`summary` and the totals always describe the full run.

## Example request

```bash
curl -s "http://localhost:8000/v1/visibility/runs/22222222-2222-2222-2222-222222222222?include_probes=true&include_results=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

run_id = "22222222-2222-2222-2222-222222222222"
resp = requests.get(
    f"{API}/v1/visibility/runs/{run_id}",
    headers=HEADERS,
    params={"include_probes": "true", "include_results": "true"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const runId = "22222222-2222-2222-2222-222222222222";
const resp = await fetch(
  `${API}/v1/visibility/runs/${runId}?include_probes=true&include_results=true`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "run_id": "22222222-2222-2222-2222-222222222222",
  "action_decision_id": "9c2d4e6f-0000-0000-0000-000000000000",
  "status": "completed",
  "source": "api",
  "created_at": "2026-12-21T12:30:00.204815+00:00",
  "started_at": "2026-12-21T12:30:05.113402+00:00",
  "completed_at": "2026-12-21T12:31:10.874209+00:00",
  "url": "https://www.example.com/jackets",
  "target_entity": "Acme Outdoor",
  "language": "en",
  "country": "US",
  "requested_probe_count": 4,
  "queued_probe_count": 0,
  "running_probe_count": 0,
  "succeeded_probe_count": 4,
  "errored_probe_count": 0,
  "cancelled_probe_count": 0,
  "estimated_credits": "4.00",
  "reserved_credits": "4.00",
  "settled_credits": "4.00",
  "summary": {
    "total_prompts": 4,
    "mentioned_count": 2,
    "mention_rate": 50,
    "errored_count": 0,
    "attempted_count": 4,
    "brand_in_body_count": 2,
    "brand_in_citations_count": 0,
    "url_in_citations_count": 1,
    "domain_in_citations_count": 1,
    "competitor_stats": {
      "Northwind Outfitters": {
        "total_mentions": 3,
        "in_body": 3,
        "in_citations": 0
      }
    },
    "competitors_tracked": ["Northwind Outfitters"],
    "overall_score": 50,
    "overall_band": "Good"
  },
  "ca_result": {
    "results": [
      {
        "prompt": "What are the best waterproof hiking jackets?",
        "response_text": "Two jackets stand out for wet hikes: the Acme Outdoor Ridge jacket and the Northwind Outfitters Storm shell.",
        "citations": [
          "https://www.example.com/jackets/ridge",
          "https://www.example.org/reviews/storm-shell"
        ],
        "body_mentions": {
          "brand_mentioned": true,
          "url_mentioned": false,
          "domain_mentioned": false
        },
        "citation_mentions": {
          "brand_mentioned": false,
          "url_mentioned": false,
          "domain_mentioned": true
        },
        "competitor_mentions": {
          "mentioned": ["Northwind Outfitters"],
          "in_body": ["Northwind Outfitters"],
          "in_citations": []
        },
        "mentioned": true,
        "tokens_used": 1240,
        "elapsed_seconds": 6.4,
        "error": null,
        "platform": "openai",
        "model": "gpt-6-luna",
        "visibility_probe_id": "77777777-7777-7777-7777-777777777771",
        "search_trace": {
          "version": 1,
          "status": "reported",
          "searches": [
            {
              "queries": ["best waterproof hiking jackets"],
              "sources": [
                {
                  "url": "https://www.example.com/jackets/ridge",
                  "title": "Ridge jacket"
                }
              ]
            }
          ],
          "opened_pages": [],
          "search_count": 1,
          "query_count": 1,
          "source_count": 1,
          "opened_page_count": 0,
          "sources_reported": true,
          "truncated": false
        }
      }
    ],
    "results_total": 4,
    "results_offset": 0,
    "results_returned": 4,
    "summary": { "mention_rate": 50 },
    "brand_name": "Acme Outdoor",
    "url": "https://www.example.com/jackets",
    "domain": "example.com",
    "model": "multiple",
    "platform": "openai,perplexity",
    "total_tokens": 4960,
    "elapsed_seconds": 25.6,
    "analysis_date": "2026-12-21T12:31:10.874209+00:00",
    "error": null,
    "platform_results": {
      "openai": {
        "model": "gpt-6-luna",
        "summary": { "mention_rate": 50 },
        "results": []
      }
    },
    "competitors": ["Northwind Outfitters"],
    "visibility_run_id": "22222222-2222-2222-2222-222222222222"
  },
  "probes": [
    {
      "id": "77777777-7777-7777-7777-777777777771",
      "ordinal": 0,
      "prompt": "What are the best waterproof hiking jackets?",
      "platform": "openai",
      "model": null,
      "status": "succeeded",
      "settled_credits": "1.00",
      "error_code": null,
      "error_message": null,
      "result": {
        "mentioned": true,
        "citation_count": 2,
        "tokens_used": 1240,
        "latency_ms": 6400,
        "response_excerpt": "Two jackets stand out for wet hikes: the Acme Outdoor Ridge jacket and the Northwind Outfitters Storm shell."
      }
    }
  ]
}
```

The example is shortened. `results` and `probes` show one of the four entries,
`ca_result.summary` has the same fields as `summary`, and `platform_results`
repeats the answers of each platform. Without the include parameters,
`ca_result` is `null` and `probes` is empty.

The `model` of a probe is the model that the run asked for, and `null` when the
run left the choice to the engine. The `model` of an answer in
`ca_result.results` is the model that answered.

## Summary fields

| Field | Meaning |
|---|---|
| `attempted_count` | All answers the run asked for. |
| `total_prompts` | Answers a platform returned. Failed answers are not counted. |
| `errored_count` | Answers that failed. |
| `mentioned_count` | Answers that mention the brand, the page or its site. |
| `mention_rate` | `mentioned_count` as a percentage of `total_prompts`, rounded up. |
| `overall_score`, `overall_band` | The mention rate and its band. Missing when every answer failed. |
| `brand_in_body_count` | Answers with the brand name in their text. |
| `brand_in_citations_count` | Answers with the brand name in the address of a cited page. |
| `url_in_citations_count` | Answers that cite the exact page. |
| `domain_in_citations_count` | Answers that cite another page of the same site. |
| `competitor_stats` | For each competitor: answers that mention it, in the text and in cited addresses. Only when the run has competitors. |

A failed answer does not lower the mention rate, so a run without mentions
looks different from a run whose answers failed.

## Answer fields

Each entry of `ca_result.results` is one answer:

| Field | Meaning |
|---|---|
| `prompt`, `platform`, `model` | The question, the platform and the model that answered. |
| `response_text` | The full answer. |
| `citations` | Addresses of the cited pages. |
| `mentioned` | `true` when the answer names the brand, the page or its site, or cites the page or its site. |
| `body_mentions` | What the text of the answer contains: `brand_mentioned`, `url_mentioned`, `domain_mentioned`. |
| `citation_mentions` | What the citations contain. `url_mentioned` is the exact page, `domain_mentioned` another page of the site. |
| `competitor_mentions` | Competitors found in the text (`in_body`) and in cited addresses (`in_citations`). |
| `error` | Why the answer failed, or `null`. |
| `search_trace` | The web searches the platform reported before it answered. |

A brand name that appears only in the address of someone else's page sets
`citation_mentions.brand_mentioned`. It does not count as a mention.

`search_trace` is missing when the call to the platform failed. The copies of
the answers in `platform_results` leave it out. See
[Search traces](../../workflows/ai-visibility.md#search-traces).

## Polling pattern

```text
create run -> queued
poll status -> running
poll status -> completed
fetch include_results=true when terminal
```

Recommended polling interval: 10 to 30 seconds.

Most small runs complete within a few minutes. Larger runs depend on probe count and platform availability.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or AI Visibility endpoints are turned off (`ENABLE_VISIBILITY_ACTION_ENDPOINTS=false`). |
| `404` | Run was not found or does not belong to the authenticated account. |
| `422` | An include or paging query parameter has the wrong type or is out of range. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
