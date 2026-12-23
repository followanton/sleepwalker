---
title: Run test
description: Run a saved test now, wait for the result and read the full analysis.
---

Runs a saved test now and returns the result when the run has finished.

The request stays open while Sleepwalker works. That can take several minutes,
so set a long timeout in your client. If the connection ends early, the engine
still finishes the run and stores the result. [Read results](runs.md) then
returns it.

To queue work and poll for the result instead, use
[Create visibility run](../visibility/create-run.md) or
[Create content run](../content-intelligence/create-run.md).

## Endpoint

```http
POST /v1/tests/{test_id}/run
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
tests:run
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `test_id` | string | Saved test UUID. |

The request has no body.

## Credits

| Type of test | Credits per run |
|---|---|
| `ai_citations` | Number of prompts times the `credits_per_probe` of every platform's model. Two prompts on the default models of ChatGPT and Perplexity use 4 credits. |
| `content_intelligence` | 6. The run does a `full` analysis. Scheduled runs do a `score` analysis for 3 credits. |

A run that ends as `fail`, `denied` or `site_error` uses no credits. An AI
Visibility run ends as `fail` when every question failed. A `completed` one uses
its full price, even when a platform did not answer some of the prompts.

## Example request

```bash
curl -s -X POST "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111/run" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.post(
    f"{API}/v1/tests/11111111-1111-1111-1111-111111111111/run",
    headers=HEADERS,
    timeout=900,
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
// Node.js stops waiting for an answer after five minutes. The run goes on.
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(
  `${API}/v1/tests/11111111-1111-1111-1111-111111111111/run`,
  {
    method: "POST",
    headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
  },
);
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "test_id": "11111111-1111-1111-1111-111111111111",
  "test_type": "ai_citations",
  "status": "completed",
  "explanation": "Brand mentioned in 2/4 responses (50% mention rate) [OPENAI,PERPLEXITY]",
  "url": "https://www.example.com/jackets",
  "timestamp": "2026-12-21T09:05:12.482113+00:00",
  "run_id": "55555555-5555-5555-5555-555555555555",
  "overall_score": 50,
  "overall_band": "Good",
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
        "mentioned": true,
        "tokens_used": 1240,
        "elapsed_seconds": 6.4,
        "error": null,
        "platform": "openai",
        "model": "gpt-6-luna",
        "competitor_mentions": {
          "mentioned": ["Northwind Outfitters"],
          "in_body": ["Northwind Outfitters"],
          "in_citations": []
        }
      }
    ],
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
    }
  },
  "billing": {
    "credits_enforced": true,
    "status": "settled",
    "action_decision_id": "9c2d4e6f-0000-0000-0000-000000000000",
    "reserved_credits": "4.00",
    "settled_credits": "4.00",
    "released_credits": "0.00"
  }
}
```

The example is shortened: `results` shows one of the four answers, and some
fields are left out.

| Field | Meaning |
|---|---|
| `status` | How the run ended. See [saved test statuses](../../reference/enums.md#saved-test-statuses). |
| `explanation` | The result in one or two sentences. |
| `run_id` | ID of the stored run. Use it with [Read results](runs.md) to read the result again. |
| `overall_score`, `overall_band` | The mention rate or the content score, and its band. `null` when there is no score. |
| `ca_result` | The full analysis. |
| `billing` | The credits of this run. `null` when credit checks are turned off. |

[Read results](runs.md#response-of-a-single-run) lists what `ca_result` holds
for each type of test.

## Errors

| Status | Meaning |
|---|---|
| `400` | The test cannot run: it has no prompts or no brand name, or its URL is not the address of a public page. |
| `400` | `saved_test_over_limits`: the test has more prompts, platforms or competitors than a run allows. |
| `400` | `platform_not_configured`: the engine has no provider key for one of the platforms. |
| `401` | Missing or invalid API key. |
| `402` | `insufficient_credits`: the balance does not cover the run. Nothing was started. |
| `403` | API key is missing `tests:run`. |
| `404` | Test was not found or does not belong to the authenticated account. |
| `429` | `too_many_active_runs`: the account already has three of these runs in progress. |
| `500` | The run finished, but its result could not be stored. It uses its credits. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
