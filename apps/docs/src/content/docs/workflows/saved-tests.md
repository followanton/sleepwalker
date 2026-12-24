---
title: Saved tests
description: Repeat a check every day or week, follow its results over time and get an email when a number drops.
---

A saved test keeps the settings of a check, so that you can repeat it.
Sleepwalker runs it every day or every week, or only when you start it. It
stores every run. You can follow how a result changes over time and get an email
when it drops.

| Type | What each run does |
|---|---|
| `ai_citations` | [AI Visibility](ai-visibility.md): asks AI platforms your prompts and checks the answers for your brand and page. |
| `content_intelligence` | [Content Intelligence](content-intelligence.md): scores the content of a page. |

Saved tests need the full app, because its scheduler starts the runs.
[Local mode](../mcp/local.md) does not have them.

## Create a scheduled check

A schedule starts runs until you stop it, and each run uses credits and your
provider keys. The example below asks ChatGPT and Perplexity two questions every
week, which uses 4 credits a week.

With an MCP client, describe the check in your own words:

```text
Check every week whether ChatGPT and Perplexity mention Acme Outdoor (https://www.example.com/jackets) when asked for the best waterproof hiking jackets and for brands that make durable ones.
```

The client creates the test with `create_sleepwalker_test`. Check the prompts,
the platforms and the schedule before you agree.

With the CLI:

```bash
sleepwalker tests create \
  --type ai_citations \
  --name "Hiking jackets" \
  --url https://www.example.com/jackets \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --prompt "Which brands make durable hiking jackets?" \
  --platform openai,perplexity \
  --schedule weekly
```

With the API:

```bash
curl -s "http://localhost:8000/v1/tests" \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Hiking jackets",
    "url": "https://www.example.com/jackets",
    "test_type": "ai_citations",
    "brand_name": "Acme Outdoor",
    "prompts": [
      "What are the best waterproof hiking jackets?",
      "Which brands make durable hiking jackets?"
    ],
    "platforms": ["openai", "perplexity"],
    "schedule": "weekly"
  }'
```

The answer contains the ID of the test. To find the ID later, use
`sleepwalker tests list` or [List tests](../api/tests/list.md), or ask your MCP
client for your saved tests.

A Content Intelligence test needs only a name, a page and a schedule:

```bash
sleepwalker tests create \
  --type content_intelligence \
  --name "Jackets page" \
  --url https://www.example.com/jackets \
  --schedule daily
```

[Create test](../api/tests/create.md) explains every setting, such as
competitors, models, language and country.

## How a schedule works

- The first run starts within about 10 minutes. The scheduler looks for tests
  that are due every 10 minutes and starts up to five each time.
- The next run is due one day or seven days after the start of the last run. A
  run that you start yourself counts too.
- A scheduled Content Intelligence run scores the page for 3 credits. A run that
  you start yourself does the full analysis for 6. An AI Visibility run costs the
  same either way.
- When your credits do not cover a run, Sleepwalker skips it and tries again at
  one of the next checks.
- When the address of the page is no longer public, Sleepwalker stops the
  schedule and sets the status of the test to `denied`.

## Read the results

With an MCP client, ask for the latest results of the test. The client has
one tool for each question:

| Question | Tool |
|---|---|
| How did the last runs of this test go? | `get_sleepwalker_test_results` |
| What did one run find? | `get_sleepwalker_run_result` |
| What exactly did the platform answer? | `get_sleepwalker_prompt_response` |
| What is new across all tests? | `get_sleepwalker_summaries` |
| Which advice for this page keeps coming back? | `get_sleepwalker_consistent_recommendations` |

With the CLI, one command lists the runs and shows the newest one:

```bash
sleepwalker tests results 11111111-1111-1111-1111-111111111111
```

```text
Runs of Hiking jackets
  55555555-5555-5555-5555-555555555555  2026-12-21 09:05 UTC  completed  mention rate 50%  down 25 points
  66666666-6666-6666-6666-666666666666  2026-12-14 09:04 UTC  completed  mention rate 75%

Run ID  55555555-5555-5555-5555-555555555555
Date    2026-12-21 09:05 UTC
Status  completed
URL     https://www.example.com/jackets

Mention rate  50% (2 of 4 answers)

What are the best waterproof hiking jackets?
  1  openai      gpt-6-luna  mentioned in the answer  2 sources, your site is one of them
  3  perplexity  sonar       mentioned in the answer  2 sources, your page is one of them

Which brands make durable hiking jackets?
  2  openai      gpt-6-luna  not mentioned            1 source
  4  perplexity  sonar       not mentioned            1 source
```

Add `--answer 1` to read the first answer with its sources and web searches. Add
`--run <run_id>` to read an older run.

With the API, [Read results](../api/tests/runs.md) returns the list of runs
and the complete result of one run.

## Run it now

You do not have to wait for the schedule, and a test does not need one:

```bash
sleepwalker tests run 11111111-1111-1111-1111-111111111111
```

The command waits for the result and prints it. With the API, use
[Run test](../api/tests/run.md).

MCP clients can start a saved Content Intelligence test: they pass its `test_id`
to `create_sleepwalker_content_run`. They cannot start a saved AI Visibility
test. For an answer right away, ask for a separate AI Visibility run with the
same prompts.

## Change or stop it

Only the settings that you name change. This stops the schedule and keeps the
test with its results:

```bash
sleepwalker tests update 11111111-1111-1111-1111-111111111111 --schedule none
```

To do the same with an MCP client, ask it to stop the schedule of the test. With
the API, send `"schedule": "off"` to [Change test](../api/tests/update.md).

New prompts, platforms, models, competitors and tags replace the old ones. To
add a prompt, send the complete new list.

To remove a test with all its runs and results, delete it. You cannot undo this:

```bash
sleepwalker tests delete 11111111-1111-1111-1111-111111111111
```

MCP clients use `delete_sleepwalker_test`, and the API has
[Delete test](../api/tests/delete.md). A test cannot be deleted while a scheduled
run is in progress.

## Get alerts by email

Sleepwalker can send you an email when a scheduled run finds that a mention rate
fell or a score is too low:

1. Add your mail server to `deploy/compose/.env`, at least `SMTP_HOST` and
   `SMTP_FROM`. [Configuration](../self-hosting/configuration.md#email-alerts)
   lists all settings.
2. Restart the stack so that the engine reads them:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml up -d --wait
   ```

3. Set the address that receives the alerts:

   ```bash
   docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py accounts update --email you@example.com
   ```

A test with a schedule gets an alert level automatically. You can choose another
one from 1 to 100 with `--alert-threshold`, or with `alert_threshold` in the API
and in MCP tools:

| Type | Sends an alert when | Default level |
|---|---|---:|
| `ai_citations` | The mention rate fell by at least this many percentage points since the previous run. | 20 |
| `content_intelligence` | The score is below this number. | 55 |

The first run of a test never sends an alert, and neither does a run that you
start yourself. The email names the test, its page and the numbers that changed.
It never contains text from the page or from AI answers.

To turn the emails of one test off, use
`sleepwalker tests update <test_id> --no-notify`, or set `notify` to `false` with
the API or an MCP client. For the whole account, use
`manage.py accounts update --alerts off`.

## Limits and statuses

An account can have 100 saved tests.
[Limits](../reference/limits.md#saved-tests) lists the other limits, and
[Statuses](../reference/enums.md#saved-test-statuses) explains how a run can end.
