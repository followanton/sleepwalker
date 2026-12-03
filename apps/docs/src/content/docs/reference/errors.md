---
title: Errors
description: Error response shapes and common error codes.
---

Sleepwalker API errors use a `detail` field.

Simple errors return a string:

```json
{
  "detail": "Missing or invalid Authorization header"
}
```

Schema validation errors return a list. This happens before endpoint logic runs:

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

Action denials and some domain errors return a structured object. Depending on
the endpoint, the machine-readable key is `reason` or `error`:

```json
{
  "detail": {
    "reason": "invalid_request",
    "action_decision_id": "9c2d4e6f-...",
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
| `400` | The request passed schema validation but has an invalid URL, cursor, filter or field combination. |
| `401` | Missing or invalid authentication. |
| `402` | Insufficient credits for an action that checks the balance. |
| `403` | The key lacks the required scope, the account is suspended or the action is turned off. |
| `404` | The resource does not exist or belongs to another account. |
| `413` | The request body is larger than `MAX_REQUEST_BODY_BYTES` (2 MiB by default). |
| `422` | A required body or query field is missing, has the wrong type or breaks a declared bound. |
| `429` | The API key's rate limit was exceeded, or the account already has the most page actions or saved test runs in progress. |
| `500` | Extraction, a provider call or another server operation failed. |
| `503` | The action is temporarily unavailable. |

API key requests are limited to 300 per hour by default (`API_KEY_RATE_LIMIT_PER_HOUR`).
Endpoint error tables call out expected domain errors; any authenticated API
endpoint can also return `401`, `403`, or `429`, and storage-backed work can
return `500` or `503`.

## Common machine-readable values

Structured action errors may include these `reason` or `errors` values:

| Value | Meaning |
|---|---|
| `missing_scope` | The key does not include the required scope. |
| `user_suspended` | The account cannot run actions. |
| `invalid_request` | Request validation failed. See `errors`. |
| `insufficient_credits` | No billable work could be queued with the current balance. |
| `unsupported_platform` | Platform is not supported. |
| `platform_not_configured` | The engine has no provider key for the platform. The response lists the configured platforms. |
| `too_many_prompts` | Prompt count exceeds the visibility run limit. |
| `too_many_platforms` | Platform count exceeds the visibility run limit. |
| `too_many_probes` | Probe count exceeds the visibility run limit. |
| `too_many_competitors` | Competitor count exceeds the visibility run limit. |
| `prompt_too_long` | One prompt exceeds the prompt length limit. |
| `saved_test_over_limits` | A saved test has more prompts, platforms, probes or competitors than a run allows. `errors` names the limit. |
| `too_many_active_actions` | The account already has the most page actions in progress (`MAX_ACTIVE_PAGE_ACTIONS_PER_USER`). |
| `too_many_active_runs` | The account already has the most saved test runs in progress (`MAX_ACTIVE_MANAGED_RUNS_PER_USER`). |
| `invalid_cursor` | `starting_after` does not match a visible run. |
