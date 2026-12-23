---
title: Saved test tools
description: Use MCP to create, change and delete saved tests and their daily or weekly schedules.
---

A saved test keeps its settings on your server. It runs every day, every week or
only when you start it, and the server keeps the result of each run. With these
tools, an agent can set up such tests in a conversation.

| Tool | Purpose | Scope |
|---|---|---|
| `create_sleepwalker_test` | Create a saved test. | `tests:write` |
| `update_sleepwalker_test` | Change a test, or start, change or stop its schedule. | `tests:write` |
| `delete_sleepwalker_test` | Delete a test and all its runs. | `tests:write` |

`list_sleepwalker_tests` finds existing tests, and the other [read
tools](read-tools.md) read their results. [Local mode](../local.md) has no saved
tests.

These tools use no credits, but every run of a test does, and a schedule goes on
until someone stops it. An agent should name the schedule and the [expected
credits](#credits), and ask the user, before it creates a scheduled test.

## create_sleepwalker_test

These inputs apply to both types of test:

| Input | Type | Required | Notes |
|---|---|---:|---|
| `name` | string | Yes | Up to 200 characters. |
| `url` | string | Yes | Address of the public page to check. |
| `test_type` | string | Yes | `ai_visibility` or `content_intelligence`. It cannot change later. |
| `schedule` | string | No | `daily`, `weekly` or `off`. Defaults to `off`. |
| `alert_threshold` | integer | No | 1 to 100, or 0 for no alert. See [Alerts](#alerts). |
| `notify` | boolean | No | `false` turns the alert emails of this test off. Defaults to `true`. |
| `tags` | string[] | No | Up to 20 labels for your own use, each up to 40 characters. |
| `language` | string | No | Language code such as `en` or `pt-BR`. Defaults to `en`. |
| `country` | string | No | Two-letter country code. Defaults to `US`. |

These inputs are only for `ai_visibility`:

| Input | Type | Required | Notes |
|---|---|---:|---|
| `brand_name` | string | Yes | Brand to look for in the answers. |
| `prompts` | string[] | Yes | 1 to 100 questions for the AI platforms, each up to 500 characters. |
| `platforms` | string[] | No | Any of `openai`, `perplexity`, `grok` and `gemini`. Labels such as `ChatGPT` work too. Defaults to every platform with a provider key. |
| `models` | object | No | Model for each platform, for example `{"openai": "latest"}`. See [Model selection](visibility-runs.md#model-selection). |
| `competitors` | string[] | No | Up to 10 competitor names to look for as well. |

The number of prompts times the number of platforms can be at most 400. An
account can have up to 100 saved tests.

The answer has the whole test, with its ID and the values that the server filled
in:

```json
{
  "test": {
    "id": "11111111-1111-1111-1111-111111111111",
    "name": "Hiking jackets",
    "url": "https://www.example.com",
    "test_type": "ai_citations",
    "schedule": "weekly",
    "status": "idle",
    "last_run": null,
    "brand_name": "Acme Outdoor",
    "prompt_count": 1,
    "prompts": ["What are the best waterproof hiking jackets?"],
    "platforms": ["openai", "perplexity"],
    "models": {},
    "competitors": [],
    "tags": [],
    "language": "en",
    "country": "US",
    "alert_threshold": 20,
    "notify": true,
    "created_at": "2026-12-21T09:00:00+00:00",
    "updated_at": "2026-12-21T09:00:00+00:00",
    "ai_platforms": "openai,perplexity"
  }
}
```

AI Visibility tests have the type `ai_citations` in every answer. `ai_platforms`
is the older name of `platforms`. Use `platforms`.

## update_sleepwalker_test

Pass the `test_id` and only the inputs that change. They are the same as for
`create_sleepwalker_test`, except `test_type`.

- `schedule: "off"` stops the schedule. The test and its results stay.
- `prompts`, `platforms`, `models`, `competitors` and `tags` replace the old
  value completely. To add one prompt, read the current ones with
  `get_sleepwalker_test_results` and send the whole new list.
- An empty list or object clears `competitors`, `tags` and `models`. `prompts`
  and `platforms` cannot be empty.
- When you remove a platform that `models` names, send the new `models` in the
  same call.

The answer has the whole test, in the same shape as above.

## delete_sleepwalker_test

| Input | Type | Required | Notes |
|---|---|---:|---|
| `test_id` | string | Yes | ID of the test to delete. |

This deletes the test with all its runs and cannot be undone. An agent should
ask the user first. To keep the results and only stop new runs, set the schedule
to `off` instead.

While a run of the test is in progress, the tool fails with the reason
`test_running`. A run that still waits in the queue is deleted with the test,
and its reserved credits go back to the account.

## When a test runs

A new test with a schedule first runs within about 10 minutes. After that, it
runs one day or seven days after its last run.

To run a test at any other time:

- For Content Intelligence, call
  [`create_sleepwalker_content_run`](content-intelligence.md#create_sleepwalker_content_run)
  with the `test_id`.
- For AI Visibility, no MCP tool starts a saved test. Use the
  [API](../../api/tests/run.md) or `sleepwalker tests run <test_id>` in the
  [CLI](../../cli/index.md). An agent that needs an answer now can create a
  [separate run](visibility-runs.md) with the same prompts.

## Credits

| Test | Credits for each run |
|---|---|
| AI Visibility | The number of prompts times the credits of the chosen models. Five prompts on ChatGPT and Perplexity with their default models use 5 x (1 + 1) = 10. |
| Content Intelligence, on a schedule | 3 |

`list_sleepwalker_visibility_models` shows the credits of each model. A
scheduled run that the balance cannot cover does not start, and the server tries
again later. See [MCP credits](../reference/credits.md).

## Alerts

`alert_threshold` decides when a scheduled run sends an email to the account:

| Test | Sends an alert when | Default with a schedule |
|---|---|---:|
| AI Visibility | The mention rate fell by at least this many percentage points since the previous run. | 20 |
| Content Intelligence | The score is below this number. | 55 |

The first run of a test never sends one. Emails need SMTP settings on the
server. [Get alerts by
email](../../workflows/saved-tests.md#get-alerts-by-email) explains them.

## Errors

| Reason | Meaning |
|---|---|
| `invalid_saved_test` | An input has a value that is not allowed. `field` names it, and `message` says what is. |
| `platform_not_configured` | The server has no provider key for a platform in the request. |
| `nothing_to_change` | The update had no input besides `test_id`. |
| `saved_test_limit` | The account already has 100 saved tests, or the limit you set. |
| `test_running` | The test cannot be deleted while it runs. |

## Example prompts

```text
Every week, check whether ChatGPT and Perplexity recommend Acme Outdoor for these five questions. Tell me first what that uses.
```

```text
Stop the schedule of my hiking jackets test, but keep the results.
```

```text
Add "Which brands make durable hiking jackets?" to the prompts of the hiking jackets test.
```
