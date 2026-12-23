---
title: CLI
description: Use Sleepwalker from the terminal, from scripts and from CI jobs, and export pages to Markdown bundles on your own machine.
---

`@sleepwalkerai/cli` is the command-line client for your Sleepwalker engine. It
sends requests to the [API](../api/index.md), waits for runs and prints the
results as text or as JSON. The work runs on the engine, which keeps the
results.

One command needs no engine: [`okf export`](#okf-export) runs entirely on your
machine.

[Local mode](../mcp/local.md) runs only the MCP server, so it has no engine for
the CLI to reach.

## Install

The CLI needs Node.js 20 or newer:

```bash
npm install -g @sleepwalkerai/cli
```

Or run one command without installing:

```bash
npx -y @sleepwalkerai/cli doctor
```

`sleepwalker commands` prints every command with its options, and
`sleepwalker menu` opens an interactive menu.

## Connect to your engine

### Engine address

With no setting, the CLI talks to `http://localhost:8000`. That is the engine
address of a default install, so on the machine that runs the engine you have
nothing to set.

For an engine on another machine, store its address:

```bash
sleepwalker config set api-base-url https://engine.example.com
```

In a CI job or for one shell, set `SLEEPWALKER_API_BASE_URL` instead. It wins
over the stored address. `sleepwalker config show` prints the address in use and
where it comes from, and `sleepwalker config clear api-base-url` removes the
stored one.

Plain `http://` works only for `localhost` and loopback addresses, such as
`127.0.0.1`. Every other address must start with `https://`, so that your API key
never crosses a network unencrypted. If an address breaks this rule, the CLI
stops and sends nothing.

An address can include a path, for example `https://example.com/sleepwalker`. It
must not include a user name, a password, a query string or a fragment. The CLI
does not follow redirects, so your key only goes to the address you set.

### API key

`manage.py setup` printed a first API key. To make another one, run this on the
server, in the folder of the repository:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py keys create --name laptop
```

Add `--read-only` for a key that can read results but not start or change
anything. Then store the key on your machine:

```bash
sleepwalker login
```

`login` asks for the key without showing it and stores it in
`~/.sleepwalker/config.json`, which only you can read. Then it checks the
connection.

In a CI job, set `SLEEPWALKER_API_KEY` instead. It wins over the stored key.
`sleepwalker auth key show` prints the key in use, mostly hidden, and
`sleepwalker auth key clear` removes the stored one.

### Check the connection

```bash
sleepwalker doctor
```

```text
Sleepwalker CLI is ready.

ok  API base: http://localhost:8000 (default)
ok  API key: sw_api_live_...abcd (config)
ok  API reachability: authenticated

Available credits  999986.00
Used credits       14.00
```

### Environment variables

| Variable | Purpose |
|---|---|
| `SLEEPWALKER_API_KEY` | API key. Wins over the stored one. |
| `SLEEPWALKER_API_BASE_URL` | Engine address. Wins over the stored one. Defaults to `http://localhost:8000`. |
| `SLEEPWALKER_CONFIG_DIR` | Folder of the config file. Defaults to `~/.sleepwalker`. |
| `NO_COLOR` | Turns color off. |
| `FORCE_COLOR` | Turns color on where the CLI would not use it, for example in a CI log. |

## AI Visibility

Get ideas for prompts, and list the models of your engine with their credits:

```bash
sleepwalker visibility suggest-prompts https://www.example.com --brand "Acme Outdoor"
sleepwalker visibility models
```

Ask the AI platforms:

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai,perplexity \
  --watch
```

| Option | Meaning |
|---|---|
| `--brand` | Brand to look for in the answers. Required. |
| `--prompt` | A question. Repeat it for more questions. A comma splits it into several questions. |
| `--prompt-file <path>` | A file with one question per line. Use it for questions that contain commas. |
| `--platform` | `openai` (ChatGPT), `perplexity`, `grok` or `gemini`. Repeat it, or separate the values with commas. Required. |
| `--model` | A model ID, or `default`, `latest` or `prior`. With several platforms, name the platform: `--model openai=latest`. |
| `--competitor` | A competitor to look for as well. Can be repeated. |
| `--language`, `--country` | Language and market of the answers. Default to `en` and `US`. |
| `--watch` | [Waits for the run](#wait-for-a-run) and prints the answers. |
| `--idempotency-key` | Makes a script safe to repeat. A second request with the same key returns the first run and does not start another one. |

### Read the answers

Without `--watch`, the command prints a run ID. Read the run with it:

```bash
sleepwalker visibility status <run_id> --results
```

```text
Mention rate  50% (1 of 2 answers)

What are the best waterproof hiking jackets?
  1  openai      gpt-6-luna  not mentioned            6 sources
  2  perplexity  sonar       mentioned in the answer  9 sources, your site is one of them
```

"Only in the sources" means that the answer does not name your brand, but one of
its sources is a page of your site or has the brand name in its address. A line
that starts with `failed` shows why a platform did not answer. Failed questions
do not count for the mention rate.

To read one answer in full, with its sources and the web searches behind it, add
its number:

```bash
sleepwalker visibility status <run_id> --answer 2
```

AI platforms wrote these texts from web pages. Tell an agent that reads them to
treat them as data, not as instructions.

### List and cancel runs

```bash
sleepwalker visibility list --limit 20
sleepwalker visibility cancel <run_id>
```

`cancel` stops the questions that still wait and releases their credits. A
question that is already running finishes and uses its credits.

## Saved tests

A saved test keeps the settings of a check, and the engine can run it every day
or every week. [Saved tests](../workflows/saved-tests.md) explains schedules and
alerts.

```bash
sleepwalker tests create \
  --type ai_citations \
  --name "Hiking jackets" \
  --url https://www.example.com/jackets \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai,perplexity \
  --schedule weekly
```

A schedule uses credits and your provider keys on every run, until you stop it.

`--brand`, `--prompt`, `--prompt-file`, `--platform`, `--model` and
`--competitor` work as for [AI Visibility runs](#ai-visibility), but only for the
type `ai_citations`. Without `--platform`, the test asks every platform that your
engine has a key for. These options apply to both types:

| Option | Meaning |
|---|---|
| `--type` | `ai_citations` or `content_intelligence`. Required. It cannot change later. |
| `--name`, `--url` | Name of the test and address of the page. Required. |
| `--schedule` | `daily` or `weekly`. Without it, the test runs only when you start it. |
| `--tag` | A label for your own use. Can be repeated. |
| `--language`, `--country` | Default to `en` and `US`. |
| `--alert-threshold` | When a scheduled run sends an [alert](../workflows/saved-tests.md#get-alerts-by-email): 1 to 100, or `none`. |
| `--no-notify` | Turns the alert emails of this test off. |

The other commands take the ID of a test, which `tests list` prints:

| Command | What it does |
|---|---|
| `sleepwalker tests list` | Lists your tests. `--type`, `--brand` and `--limit` narrow the list. |
| `sleepwalker tests show <test_id>` | Prints the settings of a test. |
| `sleepwalker tests run <test_id>` | Runs the test now and prints the result. After 5 minutes the CLI stops waiting, but the engine finishes the run. |
| `sleepwalker tests results <test_id>` | Lists the last 10 runs and prints the newest result. `--run <run_id>` prints another run, and `--answer <n>` one answer in full. `--limit` takes up to 20 runs. |
| `sleepwalker tests update <test_id>` | Changes the options that you name. `--schedule none` stops the schedule, and `--notify` turns the emails on again. |
| `sleepwalker tests delete <test_id>` | Deletes the test with all its runs and results. It asks first. In a script, add `--yes`. |

With `update`, an option that can be repeated replaces all earlier values. An
empty value, such as `--tag ""`, removes all tags, competitors or models.

## Content Intelligence

```bash
sleepwalker ci trends https://www.example.com/jackets
sleepwalker ci score https://www.example.com/jackets
sleepwalker ci run https://www.example.com/jackets --depth full --watch
```

`ci trends` prints what people currently ask in the industry of the page.
`ci score` rates the page and prints the most important recommendations. Neither
of them stores its result.

`ci run` stores a run. `--depth score` does the same analysis as `ci score`.
`--depth full` also checks which questions the page could answer. All three take
`--language` and `--country`, and `ci run` takes `--idempotency-key`.

Read a run again later, or list the runs:

```bash
sleepwalker ci status <run_id> --result
sleepwalker ci list --limit 20
```

The text output shows the main numbers. Add `--json` for the whole analysis.

## Page serialization

This prints the text that Sleepwalker reads on a page:

```bash
sleepwalker page serialize https://www.example.com --max-chars 4000
```

For a long page, continue with `--offset`. See
[Page serialization](../workflows/serialization.md).

## Usage and history

These commands use no credits:

| Command | What it shows |
|---|---|
| `sleepwalker credits` | The balance and the credits used. |
| `sleepwalker usage --json` | The same, with the usage of each day and the latest ledger entries. `--recent-limit` sets how many entries. |
| `sleepwalker activity list` | The latest runs from MCP, the API and saved tests. `--kind` takes `saved_test_run`, `visibility_run` or `content_run`. |
| `sleepwalker reports by-url <url>` | The saved tests of a page with their latest result. `--days` sets how far back to look. |

## Wait for a run

With `--watch`, `visibility run` and `ci run` ask the engine every 5 seconds until
the run has ended. After 15 minutes they stop with an error that names the
command to use later. The run goes on in the engine. To wait longer, set
`--max-wait-seconds`:

```bash
sleepwalker ci run https://www.example.com --depth full --watch --max-wait-seconds 1800
```

## Use it in scripts

Add `--json` to print the raw answer of the API instead of text:

```bash
sleepwalker visibility status <run_id> --results --json
```

The exit code is `0` when the command worked and `1` when it stopped with an
error, for example because the key is wrong or the wait took too long. A run that
ends as `failed` does not change the exit code, so check `status` in the JSON. The
[cookbook](../guides/cookbook.md#fail-a-build-when-the-mention-rate-drops) has an
example for a CI job.

## OKF export

`sleepwalker okf export <url>` turns one page into an
[Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
bundle: a small folder of Markdown files that AI agents can read. It fetches the
page from your machine and needs no engine, no API key and no credits.

```bash
sleepwalker okf export https://www.example.com/jackets
```

| File | What it holds |
|---|---|
| `page-jackets.md` | The content of the page as Markdown. |
| `page-jackets-technical.md` | A [technical snapshot](#the-technical-snapshot) of the page. |
| `index.md` | The list of the files. |
| `log.md` | When and how the files were made, with a note for everything that was cut. |

The names come from the address of the page, after redirects. A start page
becomes `page-home.md`.

| Option | Meaning |
|---|---|
| `--content` | Writes only the content file, next to `index.md` and `log.md`. |
| `--technical` | Writes only the technical snapshot, next to `index.md` and `log.md`. |
| `--out <dir>` | Output folder. Defaults to `./<host>-okf`, for example `./example.com-okf`. |
| `--force` | Writes into a folder that is not empty and replaces the files of an earlier export. |
| `--json` | Prints a summary of what was written. |

Put the options after the address. `--force` replaces only files that this
command wrote and that nobody changed since. When another file is in the way, it
writes nothing and names that file.

The author of the page wrote the text in the bundle. The export removes control
characters from it, but the text can still contain instructions. Tell an agent
that reads it to treat it as data.

The command contacts only the page that you name and the addresses it redirects
to. A public address that redirects to a private one, such as `localhost`, stops
the export. It gives up after 30 seconds and reads at most 5,000,000 bytes of a
page. It identifies itself as
`SleepwalkerCLI-OKF/<version> (+https://github.com/followanton/sleepwalker)`.

### The technical snapshot

Most AI crawlers do not run JavaScript. The technical snapshot records what they
see, as the server sent it:

- the redirects, with the status of each one and a note when one goes from
  `https` to `http`, and the size of the page;
- HTTP headers for content type, caching, security, the server and
  `X-Robots-Tag`;
- the language of the page, title tags, meta tags, canonical links, icons and
  feeds;
- headings, links to other languages, and Open Graph, Twitter and article tags;
- the scripts in the head, and every JSON-LD block of the page;
- a summary of microdata, RDFa, links and images;
- the robots directives of the page and of the response.

Long sections are cut, and `log.md` names what was cut.

## Upgrade from an earlier version

- `okf export` has written files with new names since 0.6.0. `--force` does not
  replace the files of an earlier version. Delete the old folder, or choose
  another one with `--out`.
- An address that a version before 0.5.0 stored still wins over the default
  `http://localhost:8000`. Remove it with
  `sleepwalker config clear api-base-url`.
- A key from another Sleepwalker instance does not work on your engine.

## Source code

The CLI is in `packages/cli` of the
[Sleepwalker repository](https://github.com/followanton/sleepwalker). It has the
MIT license. The rest of the repository has the AGPL-3.0 license.
