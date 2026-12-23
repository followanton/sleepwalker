---
title: Get content run
description: Read the status and the result of one Content Intelligence run by run ID.
---

Returns the status of one direct Content Intelligence run and, on request, its
complete result.

To read the results of a saved test, use
[Read results](../tests/runs.md) instead.

## Endpoint

```http
GET /v1/content-intelligence/runs/{run_id}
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
| `run_id` | string | Content Intelligence run UUID. |

## Query parameters

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `include_result` | boolean | No | Include the result in `ca_result`. Defaults to `false`. |

## Example request

```bash
curl -s "http://localhost:8000/v1/content-intelligence/runs/33333333-3333-3333-3333-333333333333?include_result=true" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

run_id = "33333333-3333-3333-3333-333333333333"
resp = requests.get(
    f"{API}/v1/content-intelligence/runs/{run_id}",
    headers=HEADERS,
    params={"include_result": "true"},
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const runId = "33333333-3333-3333-3333-333333333333";
const resp = await fetch(
  `${API}/v1/content-intelligence/runs/${runId}?include_result=true`,
  { headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` } },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "run_id": "33333333-3333-3333-3333-333333333333",
  "action_decision_id": "9c2d4e6f-0000-0000-0000-000000000000",
  "test_id": null,
  "status": "completed",
  "source": "api",
  "created_at": "2026-12-21T12:39:55.310492+00:00",
  "started_at": "2026-12-21T12:39:58.902114+00:00",
  "completed_at": "2026-12-21T12:40:10.027731+00:00",
  "url": "https://www.example.com/jackets",
  "language": "en",
  "country": "US",
  "analysis_depth": "score",
  "overall_score": 76,
  "overall_band": "Good",
  "estimated_credits": "3.00",
  "settled_credits": "3.00",
  "explanation": "Content Intelligence score: 'Good'. The page compares materials and prices but does not explain care.",
  "ca_result": {
    "analysis_depth": "score",
    "extraction_engine": "static",
    "trends": {
      "industry": "Outdoor gear retail",
      "trends": [
        {
          "topic": "Waterproof jacket care",
          "description": "Shoppers ask how to wash and re-proof waterproof jackets.",
          "relevance": "high",
          "opportunity": "Add a step-by-step care guide."
        }
      ],
      "citations": ["https://www.example.org/guides/jacket-care"],
      "model": "sonar",
      "tokens_used": 812,
      "elapsed_seconds": 3.2,
      "analysis_date": "2026-12-21T12:40:03.118224+00:00",
      "url": "https://www.example.com/jackets",
      "error": null
    },
    "scores": {
      "page_type": "category",
      "scope": "Lists the Acme Outdoor hiking jackets with prices and materials.",
      "sufficiency": {
        "verdict": "partial",
        "score": 74,
        "reasoning": "The page compares materials and prices but does not explain care."
      },
      "freshness": {
        "score": 80,
        "reasoning": "The range is current, but the buying advice has no date."
      },
      "trend_scores": [
        {
          "topic": "Waterproof jacket care",
          "topic_label": "Waterproof Jacket Care",
          "canonical_id": "waterproof-jacket-care",
          "relevance": 95,
          "coverage": 20,
          "gap": "The page sells jackets but never explains how to care for them.",
          "recommendation_label": "Add a Care Guide",
          "recommendation": "Add a short care guide for washing and re-proofing jackets."
        }
      ],
      "overall_score": 76,
      "overall_band": "Good",
      "overall_score_note": null,
      "top_recommendations": [
        "Add a jacket care guide.",
        "Explain the repair service.",
        "Date the buying advice."
      ],
      "top_recommendation_labels": [
        "Add a Care Guide",
        "Explain Repairs",
        "Date the Advice"
      ],
      "model": "gpt-5.4-mini",
      "tokens_used": 2410,
      "elapsed_seconds": 6.1,
      "analysis_date": "2026-12-21T12:40:09.480121+00:00",
      "url": "https://www.example.com/jackets",
      "error": null
    }
  }
}
```

Without `include_result=true`, `ca_result` is `null`. `explanation` says the
result in one or two sentences, or why a run failed.

## Result fields

| Field of `ca_result` | Meaning |
|---|---|
| `scores.overall_score` | 70 percent of the sufficiency score plus 30 percent of the freshness score, from 0 to 100. |
| `scores.overall_band` | `Strong` from 85, `Good` from 70, `Average` from 55, `Weak` from 40, otherwise `Critical`. |
| `scores.sufficiency` | How completely the page covers its topic: a score, a verdict (`strong`, `partial` or `weak`) and the reason. |
| `scores.freshness` | How current the page looks: a score and the reason. |
| `scores.trend_scores` | For each trend: how much it matters for the page (`relevance`), how well the page covers it (`coverage`), what is missing (`gap`) and what to do about it. Trends do not change the overall score. |
| `scores.top_recommendations` | The most useful changes, with short titles in `top_recommendation_labels`. |
| `scores.page_type`, `scores.scope` | What kind of page it is and what it is about. |
| `trends` | The industry of the page, up to 5 current trends and the pages they come from. |
| `suggested_prompts` | Prompts the page could answer in AI search. Only with `full` depth. |
| `prompt_satisfaction` | For each of these prompts: why the page fits (`match_reason`), what is missing (`gap`) and what to do (`action`). `null` when this step failed. Only with `full` depth. |

Runs of saved tests also have `delta`, the difference to the previous run:
`meaningful_change`, `overall_score_delta`, `sufficiency_score_delta`,
`freshness_score_delta` and `new_meaningful_trends`. The three numbers are
`null` for the first run.

## Pages that cannot be read

A run of a page that refuses the request or shows a bot challenge ends as
`completed` with the `overall_band` `denied`. When the server of the page
returns an error (`5xx`), the band is `site_error`. Both have no score and an
empty `ca_result`, and `explanation` says why. Both release their credits.

## Polling pattern

```text
create run -> queued
poll status -> running
poll status -> completed
fetch include_result=true when terminal
```

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`, or Content Intelligence endpoints are turned off (`ENABLE_TOOLBOX_ACTION_ENDPOINTS=false`). |
| `404` | Run was not found or does not belong to the authenticated account. |
| `422` | `include_result` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
