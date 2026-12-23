---
title: Read results
description: List the stored runs of a saved test with their main numbers, and read the complete result of one run.
---

Sleepwalker stores every run of a saved test, whether it came from a schedule,
[Run test](run.md) or an MCP client. Two endpoints read the stored runs:

- The list shows the runs of one test, newest first. Each run has its main
  numbers and the change since the run before it.
- The single run returns the complete result: every answer of an AI Visibility
  test, or the full analysis of a Content Intelligence test.

Reading results uses no credits.

## Endpoints

```http
GET /v1/tests/{test_id}/runs
GET /v1/tests/{test_id}/runs/{run_id}
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope for both:

```text
runs:read
```

## Path parameters

| Parameter | Type | Description |
|---|---|---|
| `test_id` | string | Saved test UUID. |
| `run_id` | string | UUID of one run, from the list or from the answer of [Run test](run.md). |

## Query parameters

The list accepts two parameters. The single run has none.

| Parameter | Type | Required | Description |
|---|---|---:|---|
| `limit` | integer | No | Number of runs to return. Clamped between 1 and 20. Defaults to 10. |
| `starting_after` | string | No | ID of the last run of the previous page. Returns the runs before it in time. |

## Example request

List the last five runs:

```bash
curl -s "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111/runs?limit=5" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

Read one of them completely:

```bash
curl -s "http://localhost:8000/v1/tests/11111111-1111-1111-1111-111111111111/runs/55555555-5555-5555-5555-555555555555" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

This reads the newest result in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}
TEST = f"{API}/v1/tests/11111111-1111-1111-1111-111111111111"

resp = requests.get(f"{TEST}/runs", headers=HEADERS, params={"limit": 1})
resp.raise_for_status()
runs = resp.json()["runs"]

if runs:
    resp = requests.get(f"{TEST}/runs/{runs[0]['run_id']}", headers=HEADERS)
    resp.raise_for_status()
    print(resp.json()["run"])
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const headers = { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` };
const test = `${API}/v1/tests/11111111-1111-1111-1111-111111111111`;

const list = await (await fetch(`${test}/runs?limit=1`, { headers })).json();
if (list.runs.length > 0) {
  const resp = await fetch(`${test}/runs/${list.runs[0].run_id}`, { headers });
  const data = await resp.json();
  console.log(data.run);
}
```

## Response of the list

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "status": "completed"
  },
  "runs": [
    {
      "run_id": "55555555-5555-5555-5555-555555555555",
      "test_id": "11111111-1111-1111-1111-111111111111",
      "test_name": "Hiking jackets",
      "test_type": "ai_citations",
      "url": "https://www.example.com/jackets",
      "status": "completed",
      "created_at": "2026-12-21T09:05:12.482113+00:00",
      "previous_run_id": "66666666-6666-6666-6666-666666666666",
      "meaningful_change": true,
      "meaningful_change_reasons": ["mention rate changed by -25 points"],
      "mention_rate": 50,
      "overall_score": 50,
      "overall_band": "Good",
      "platform_rates": { "openai": 50, "perplexity": 50 },
      "mentioned_count": 2,
      "total_prompts": 4,
      "errored_count": 0,
      "top_competitor": "Northwind Outfitters",
      "delta_mention_rate": -25,
      "platform_deltas": { "openai": 0, "perplexity": -50 }
    }
  ],
  "has_more": true,
  "next_starting_after": "55555555-5555-5555-5555-555555555555"
}
```

The example is shortened. `test` holds the fields of
[Get test](get.md#response-fields) without `prompts`. The runs have the fields
that [Reports by URL](reports-by-url.md#response) lists for each type of test.
Send `next_starting_after` as `starting_after` to read the next page.

## Response of a single run

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "status": "completed"
  },
  "run": {
    "run_id": "55555555-5555-5555-5555-555555555555",
    "test_id": "11111111-1111-1111-1111-111111111111",
    "status": "completed",
    "created_at": "2026-12-21T09:05:12.482113+00:00",
    "url": "https://www.example.com/jackets",
    "explanation": "Brand mentioned in 2/4 responses (50% mention rate) [OPENAI,PERPLEXITY]",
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
          "model": "gpt-6-luna"
        }
      ],
      "summary": {
        "total_prompts": 4,
        "mentioned_count": 2,
        "mention_rate": 50,
        "overall_score": 50,
        "overall_band": "Good"
      }
    }
  }
}
```

The example is shortened: `results` shows one of the four answers, and some
fields are left out. `status` is one of the [saved test statuses](../../reference/enums.md#saved-test-statuses),
and `explanation` says the result in one or two sentences.

What `ca_result` holds depends on the type of test:

| Type | Fields of `ca_result` |
|---|---|
| `ai_citations` | `results` with every answer, `summary` with the counts and `platform_results` with the same answers per platform. [Get visibility run](../visibility/get-run.md#answer-fields) explains the fields. |
| `content_intelligence` | `scores`, `trends` and `delta`, the difference to the previous run. A `full` run also has `suggested_prompts` and `prompt_satisfaction`. [Get content run](../content-intelligence/get-run.md#result-fields) explains the fields. |

A run that did not get as far as an analysis, for example because the page
refused the request, has an empty `ca_result` or `null`. `explanation` says why.

## Errors

| Status | Meaning |
|---|---|
| `400` | `invalid_cursor`: `starting_after` does not match a run of the account. |
| `401` | Missing or invalid API key. |
| `403` | API key is missing `runs:read`. |
| `404` | The test or the run was not found, or does not belong to the authenticated account. |
| `422` | `limit` has the wrong type. |

API-key rate limits and temporary storage errors are documented in [Errors](../../reference/errors.md).
