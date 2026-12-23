---
title: Errors
description: Error response shapes, status codes and machine-readable values of the Sleepwalker API.
---

API errors have a `detail` field. It is a text, a list or an object.

Most errors return a text:

```json
{
  "detail": "Missing or invalid Authorization header"
}
```

A request with a missing field or a value of the wrong type returns a list with
one entry per problem:

```json
{
  "detail": [
    {
      "type": "missing",
      "loc": ["body", "url"],
      "msg": "Field required",
      "input": {}
    }
  ]
}
```

Other errors return an object. Its machine-readable value is in `reason` or
`error`, depending on the endpoint. Most objects also have a `message`:

```json
{
  "detail": {
    "message": "schedule can be daily, weekly or off",
    "reason": "invalid_saved_test",
    "field": "schedule"
  }
}
```

A refused AI Visibility run lists what is wrong in `errors`:

```json
{
  "detail": {
    "reason": "invalid_request",
    "action_decision_id": "9c2d4e6f-0000-0000-0000-000000000000",
    "required_scope": "visibility:runs:create",
    "estimated_credits": "0.00",
    "probe_count": 0,
    "errors": ["unsupported_platform"]
  }
}
```

## HTTP status codes

| Status | Meaning |
|---|---|
| `400` | The request has the right shape, but a value is not accepted: a URL, a cursor, a filter or a combination of fields. |
| `401` | The API key is missing or unknown. |
| `402` | The credit balance does not cover the work. |
| `403` | The key was revoked, has expired or lacks the scope, the account is suspended, or the action is turned off. |
| `404` | The resource does not exist or belongs to another account. |
| `409` | The account already has the most saved tests it can have, or the saved test is running. |
| `413` | The request body is larger than `MAX_REQUEST_BODY_BYTES` (2 MiB by default). |
| `422` | A field is missing, has the wrong type, or is longer or larger than allowed. Saved tests also refuse unknown field names. |
| `429` | The key made too many requests in the last hour, or the account has too many actions in progress. |
| `500` | Reading the page, a provider call or another step failed. |
| `503` | The database cannot be reached, or a step is temporarily unavailable. |

The page of each endpoint lists its own errors. Every endpoint that needs an
API key can also return `401`, `403`, `429` and `503`.

## When the database cannot be reached

The API and the MCP server answer `503` while they cannot reach the database.
The API returns:

```json
{
  "detail": "The database is not available. Try again in a moment."
}
```

The MCP server returns the same text in an `error` field.

The refused request itself used no credits, and your API key or MCP token stays
valid. Wait a few seconds and send the request again. When you create a direct
run, send the same `idempotency_key` each time. If an earlier request did go
through, you get that run back instead of a second one.

Other `503` answers name the step that failed, for example
`Credit storage is unavailable`. Try again in the same way.

If the answer stays `503`, check the database with
[`manage.py status`](../self-hosting/administration.md#status).

## Not enough credits

Work that the balance cannot cover fails with `402` before it starts:

```json
{
  "detail": {
    "error": "insufficient_credits",
    "required_credits": 6.0,
    "available_credits": 2.0
  }
}
```

[Create visibility run](../api/visibility/create-run.md) behaves differently. It
queues the probes that the balance covers and fails with `402` only when it
covers none. That answer has the shape of a refused AI Visibility run, with
`insufficient_credits` in `reason`.

To add credits, see [Credits](../self-hosting/credits.md#top-up-an-account).

## Too many requests

A key that made too many requests in the last hour gets `429`:

```json
{
  "detail": {
    "error": "rate_limited",
    "limit_per_hour": 300
  }
}
```

An account with too many actions in progress also gets `429`, with
`too_many_active_actions` or `too_many_active_runs` in `reason`. Wait until one
of them finishes. See [Rate limits](limits.md#rate-limits).

## Machine-readable values

These values appear in `reason` or `error`:

| Value | Meaning |
|---|---|
| `insufficient_credits` | The credit balance does not cover the work. |
| `invalid_cursor` | `starting_after` does not match an entry of this list. |
| `invalid_request` | The AI Visibility run breaks a rule. See the values of `errors` below. |
| `invalid_saved_test` | A value of a saved test is not accepted. `field` names the field and `message` says why. |
| `nothing_to_change` | The request to change a saved test names no field. |
| `platform_not_configured` | The engine has no provider key for a platform. `platforms` names it and `configured_platforms` lists the platforms you can use. |
| `rate_limited` | The key made too many requests in the last hour. |
| `saved_test_limit` | The account already has the most saved tests it can have. |
| `saved_test_over_limits` | The saved test needs more prompts, platforms, probes or competitors than a run allows. `errors` names the limit. |
| `test_running` | The saved test is running and cannot be deleted now. |
| `too_many_active_actions` | The account already has the most page actions in progress. |
| `too_many_active_runs` | The account already runs the most saved tests at the same time. |

These values appear in `errors`:

| Value | Meaning |
|---|---|
| `choose_probes_or_prompt_platform_matrix` | Send either `probes`, or `prompts` with `platforms`, not both. |
| `prompts_and_platforms_required` | `prompts` or `platforms` is missing. |
| `prompt_required`, `platform_required` | A prompt or a platform is empty. |
| `target_entity_required`, `url_required` | `target_entity` or `url` is empty. |
| `prompt_too_long` | A prompt has more than 500 characters. |
| `too_many_prompts` | The run has more than 100 prompts. |
| `too_many_platforms` | The run has more than four platforms. |
| `too_many_probes` | The run has more than 400 probes. |
| `too_many_competitors` | The run has more than 10 competitors. |
| `unsupported_platform` | The platform is unknown. See [Supported platforms](enums.md#supported-platforms). |
| `unsupported_model` | The platform does not offer this model. See [List visibility models](../api/visibility/list-models.md). |
| `model_required` | An entry of `models` has no model. |
| `model_platform_not_requested` | `models` names a platform that the run does not use. |
| `duplicate_model_platform` | `models` names the same platform twice. |
| `models_map_requires_prompt_platform_matrix` | `models` works only with `prompts` and `platforms`. With `probes`, set `model` on each probe. |

## Pages that cannot be analyzed

Some pages refuse automated requests or hold too little text. Serialization,
prompt suggestions, trend discovery and content scoring then answer with
`200 OK`, `billing.billable: false` and one of these fields. They use no
credits.

| Field | Meaning | Details in |
|---|---|---|
| `blocked: true` | The page returned `401`, `403` or `429`, or showed a bot challenge. | `blocked_reason`, `blocked_message` and `challenge_vendor` |
| `site_error: true` | The server of the page returned an error (`5xx`). Prompt suggestions, trend discovery and content scoring only. | `site_error_message` |
| `serialization_issue`, `prompt_generation_issue`, `trend_discovery_issue` or `content_score_issue` | The page has no usable content, or a provider returned no usable result. | `issue_kind` and `issue_message` |

Runs show the same cases as a status. See
[Saved test statuses](enums.md#saved-test-statuses).
