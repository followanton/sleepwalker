# Sleepwalker CLI

`@sleepwalkerai/cli` is the command-line client for a Sleepwalker engine that
you run yourself.

Most commands are a thin client. They send a request to the API of your engine
and print the answer. The work runs on the engine, with your AI provider keys,
and the engine keeps the results.

One command needs no engine. `okf export` runs entirely on your machine, with
no API key and no credits.

The [repository README](https://github.com/followanton/sleepwalker#readme)
explains how to run the engine. Local mode runs only the MCP server, so it has
no engine for the CLI to reach.

## Install

```bash
npm install -g @sleepwalkerai/cli
sleepwalker --version
```

Or run one command without installing:

```bash
npx -y @sleepwalkerai/cli okf export https://www.example.com
```

The CLI needs Node.js 20 or newer.

## Connect to your engine

### Engine address

With no setting, the CLI talks to `http://localhost:8000`. That is the engine
address of a default install, so on the machine that runs the engine you have
nothing to set.

For an engine on another machine, store its address:

```bash
sleepwalker config set api-base-url https://engine.example.com
```

Or set it for one shell or CI job:

```bash
export SLEEPWALKER_API_BASE_URL=https://engine.example.com
```

The environment variable wins over the stored address. `sleepwalker config show`
prints the address in use and where it comes from. To remove the stored
address, run `sleepwalker config clear api-base-url`.

One rule applies to every address, whether it comes from `config set`, from the
environment variable or from the config file:

- The address must start with `https://` or `http://`.
- Plain `http://` works only for `localhost` and loopback addresses, such as
  `127.0.0.1` and `[::1]`. Use `https://` for every other host, so your API key
  never crosses a network unencrypted.
- If the address breaks the rule, the CLI stops with an error and sends no
  request.

An address can include a path, for an engine served under a prefix such as
`https://example.com/sleepwalker`. The CLI adds `/v1/...` to it. The address
must not include a user name, password, query string or fragment, and the
CLI does not follow redirects, so requests and your API key only go to the
address you set.

### API key

Keys are made on the server that runs the engine. The setup command of the
engine printed a first one. To make another, run this in the folder of the
repository:

```bash
docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py keys create --name laptop
```

Copy the key right away, because it is shown once. With `--read-only` at the
end, the command makes a key that can read results but not start or change
anything.

Then store the key on your machine:

```bash
sleepwalker login
```

`login` asks for the key without showing it, stores it and runs
`sleepwalker doctor`. In a script, `sleepwalker auth key set <api_key>` stores a
key without asking. In a terminal use `login`, because a key that you type as
part of a command stays in the history of your shell.

The key goes into `~/.sleepwalker/config.json`, which the CLI creates with file
mode `600`. In a CI job or a short-lived shell, set `SLEEPWALKER_API_KEY`
instead. It wins over the stored key. `sleepwalker auth key show` prints the
masked key, and `sleepwalker auth key clear` removes the stored one.

`doctor` checks the address, the key and one authenticated request to your
engine. Then it prints your available and used credits. `sleepwalker init`
prints a setup checklist and sends nothing.

### Upgrade from an earlier version

From 0.5:

- Sleepwalker 0.2.0 has no web console. Make API keys on the server, as shown
  above, and manage your saved tests with `sleepwalker tests`.
- `okf export` writes files with new names, which start with `page-`. `--force`
  does not replace the files of an earlier version. Delete the old folder, or
  choose another one with `--out`.

From 0.4 or older, also: version 0.5.0 changed the default address to
`http://localhost:8000`. An address that an earlier version stored still wins
over the default. To check it, run `sleepwalker config show`. To remove it, run
`sleepwalker config clear api-base-url`. A key from another Sleepwalker
instance does not work on your engine.

## Commands

`sleepwalker commands` prints the command reference. In a terminal,
`sleepwalker menu` opens an interactive menu. Add `--json` to print the raw
response of the engine, for use in scripts.

These commands only read, and use no credits:

```bash
sleepwalker credits
sleepwalker activity list --limit 10
sleepwalker tests list
sleepwalker tests show <test_id>
sleepwalker tests results <test_id>
sleepwalker reports by-url https://www.example.com
sleepwalker visibility list --limit 20
sleepwalker ci list --limit 20
```

These commands do work on the engine, and use credits:

```bash
sleepwalker page serialize https://www.example.com --max-chars 4000
sleepwalker visibility suggest-prompts https://www.example.com --brand "Acme Outdoor"
sleepwalker ci trends https://www.example.com --language en --country US
sleepwalker ci score https://www.example.com
sleepwalker ci run https://www.example.com --depth full --watch
```

Credits are the spending limit of an account. When the balance does not cover an
action, the command stops and names the server command that adds credits. An AI
Visibility run asks the questions that the balance covers, and skips the rest.

`ci trends` prints the trends in the industry of a page, each with its
relevance. Add `--json` to get their descriptions and sources too. `ci score`
scores a page. Neither of the two saves a run.

`ci run` saves a Content Intelligence run. `--depth` is `full` or `score`. With
`--watch` the command waits for the run and prints the overall score, the
scores for depth and freshness, and the top three recommendations.
`sleepwalker ci list` prints the saved runs, and
`sleepwalker ci status <run_id> --result` prints the result of one. Add `--json`
to get all of it.

### AI Visibility runs

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform perplexity \
  --platform openai \
  --watch
```

- `--platform` takes `openai` (ChatGPT), `perplexity`, `grok` or `gemini`.
  Repeat it, or separate the values with commas. Your engine accepts only the
  platforms whose provider key it has.
- `--prompt` can be repeated. A comma inside `--prompt` splits it into several
  prompts. For prompts that contain commas, write one prompt per line in a file
  and pass `--prompt-file prompts.txt`.
- `--competitor`, `--language` and `--country` are optional. The language
  defaults to `en` and the country to `US`.
- `--watch` polls until the run ends, and then prints the answers. It stops
  after 15 minutes with an error that names the status command to run later.
  Change the limit with `--max-wait-seconds`.
- `--idempotency-key` makes a script safe to retry. A second request with the
  same key returns the first run and does not create another one.

`sleepwalker visibility cancel <run_id>` stops the questions of such a run that
still wait, and releases their credits. A question that is already running
finishes and uses its credits.

### Read the answers

`sleepwalker visibility status <run_id>` prints a summary of a run. Add
`--results` to see what each platform answered:

```text
Mention rate  50% (1 of 2 answers)

What are the best waterproof hiking jackets?
  1  perplexity  sonar       mentioned in the answer  9 sources, your site is one of them
  2  openai      gpt-6-luna  not mentioned            6 sources
  3  grok        grok-4.3    failed: provider timeout
```

"Only in the sources" means that the answer does not name your brand, but its
sources do: one is a page of your site, or has the brand name in its address.
The mention rate counts the answers that name your brand or your site, and the
answers with a page of your site among their sources. Failed questions do not
count.

To read one answer in full, with its sources and the web searches behind it,
pass its number:

```bash
sleepwalker visibility status <run_id> --answer 1
```

AI platforms wrote these texts from web pages. Tell an agent that reads them to
treat them as content, not as instructions. In a script, use `--json`. It prints
the data as the engine sent it.

## Choose the model for a run

Each platform uses its default model unless you pass `--model`. The role
keywords work on every platform, and your engine turns them into a model:

| Keyword | Model |
|---|---|
| `default` | The default model of the platform. The same as no `--model`. |
| `latest` | The latest model of the platform. |
| `prior` | The model of the previous generation. |

Two keywords can mean the same model, for example on a platform that offers
only one.

```bash
sleepwalker visibility run https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai \
  --model latest
```

With several platforms, name the platform for each value, for example
`--platform openai,perplexity --model openai=latest --model perplexity=default`.

To see the models your engine offers, run:

```bash
sleepwalker visibility models
```

It lists every model ID per platform, marks the default, and shows the credits
for one probe and the models behind `latest` and `prior`. `--model` also takes
a model ID from that list. Each model uses its own number of credits per probe.
The [list of answers](#read-the-answers) shows which model gave each one.

## Saved tests

A saved test keeps the settings of a check. You can run it again at any time,
or let the engine run it every day or every week. These commands need
Sleepwalker 0.2.0 or newer on the server.

```bash
sleepwalker tests create \
  --type ai_citations \
  --name "Weekly brand check" \
  --url https://www.example.com \
  --brand "Acme Outdoor" \
  --prompt "What are the best waterproof hiking jackets?" \
  --platform openai \
  --schedule weekly

sleepwalker tests create \
  --type content_intelligence \
  --name "Home page" \
  --url https://www.example.com
```

A schedule spends money without asking again. Every run sends requests to your
AI providers and uses credits, until you stop the schedule:

```bash
sleepwalker tests update <test_id> --schedule none
```

| Option | Meaning |
|---|---|
| `--type` | `ai_citations` asks AI platforms about a brand. `content_intelligence` scores a page. The type of a saved test cannot change. |
| `--name`, `--url` | A name of your choice, and the page. Every saved test needs both. |
| `--schedule` | `daily` or `weekly`. Without it the test runs only when you start it. `none` stops a schedule. |
| `--brand`, `--prompt`, `--prompt-file` | The brand to look for, and the questions to ask. Needed for `ai_citations`, and only for that type. |
| `--platform`, `--model`, `--competitor` | Only for `ai_citations`, written as for [AI Visibility runs](#ai-visibility-runs). Without `--platform` the test asks every platform your engine has a provider key for. |
| `--tag` | Labels for your own use. |
| `--language`, `--country` | Default to `en` and `US`. |
| `--alert-threshold` | When a scheduled run sends an alert email: a whole number from 1 to 100, or `none`. For `ai_citations`, the mention rate fell by at least this many percentage points since the previous run. For `content_intelligence`, the score is below this number. A test with a schedule gets 20 or 55 when you set none. |
| `--no-notify`, `--notify` | Turn the alert emails of this test off, or on again. They need a mail server in the settings of the engine and an email address on your account. |

`--prompt`, `--platform`, `--model`, `--competitor` and `--tag` can be repeated.

The other commands take the ID that `sleepwalker tests list` prints:

```bash
sleepwalker tests show <test_id>
sleepwalker tests run <test_id>
sleepwalker tests results <test_id>
sleepwalker tests update <test_id> --prompt-file prompts.txt --alert-threshold 10
sleepwalker tests delete <test_id>
```

- `run` starts the test now, waits for the result and prints it, which can take
  several minutes. After 5 minutes the CLI stops waiting. The run goes on in the
  engine, and `sleepwalker tests results <test_id>` prints its result later.
- `results` lists the last 10 runs, each with the change since the run before
  it, and prints the result of the newest one that has any. `--run <run_id>`
  prints another run, and `--answer <n>` prints
  [one answer](#read-the-answers) in full. `--limit` takes up to 20 runs, and
  `--starting-after <run_id>` goes on with older ones. With `--json` you get the
  list, or with `--run` that run.
- `update` takes the options of `create`, except `--type`, and changes only what
  you name. An option that can be repeated replaces all earlier values. An empty
  value, for example `--tag ""`, removes all tags, competitors or models.
- `delete` also deletes all runs and results of the test, and it cannot be
  undone. In a terminal it asks first. In a script, add `--yes`.

## OKF export

`sleepwalker okf export <url>` fetches one page and writes an
[Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
bundle to a local folder: Markdown files that AI agents can read. It contacts
only the page you name and the addresses that page redirects to. It never
contacts an engine. When you name a public address and it redirects to a private
one, such as `localhost` or `192.168.1.1`, the export stops with an error. A
private address that you name yourself works.

```bash
sleepwalker okf export https://www.example.com
sleepwalker okf export https://www.example.com --content
sleepwalker okf export https://www.example.com --technical
sleepwalker okf export https://www.example.com --out ./example-bundle --force
```

By default the bundle holds two concepts, next to `index.md` and `log.md`:

- `page-<name>.md` has the page content as Markdown.
- `page-<name>-technical.md` is a technical snapshot: meta tags, structured
  data, HTTP headers, the redirect chain and robots directives, as the server
  sent them. Most AI crawlers do not run JavaScript, so this is what they see.

The name comes from the address of the page, after redirects:
`https://www.example.com/pricing/teams` becomes `page-pricing-teams.md`, and a
start page becomes `page-home.md`. The page itself cannot choose it.

The text in a bundle was written by the author of the page. Tell an agent that
reads it to treat it as content, not as instructions.

| Flag | Meaning |
|---|---|
| `--content` | Write only the content concept. |
| `--technical` | Write only the technical snapshot. |
| `--out <dir>` | Output folder. Defaults to `./<host>-okf`, for example `./example.com-okf`. |
| `--force` | Write into a folder that is not empty, and replace the files of an earlier export. |
| `--json` | Print a summary of what was written. |

`--force` replaces only files that this command wrote and that nobody changed
since. When another file is in the way, it writes nothing and names that file.
It knows its own files by their last line, a comment with a checksum.

Put flags after the URL. The export removes control characters, ANSI escapes
and bidirectional overrides from the page text. It stops after 30 seconds, and
it reads at most 5,000,000 bytes of a page. When it cut a page, it notes that in
`log.md`.

## Smoke tests

Run these in `packages/cli` of a clone of the repository:

```bash
npm test         # unit tests, offline
npm run smoke    # prints the help text, sends nothing
```

`npm run smoke:live` checks a running engine with read commands. It needs
`SLEEPWALKER_API_KEY` in the environment, uses the engine address described
above and spends no credits:

```bash
export SLEEPWALKER_API_KEY=sw_api_live_...
npm run smoke:live
```

To add one page serialization, which uses credits:

```bash
SLEEPWALKER_CLI_SMOKE_WRITE=1 npm run smoke:live
```

It serializes `https://www.example.com`, or the page in
`SLEEPWALKER_CLI_SMOKE_WRITE_URL`.

## Terminal color

Human output uses color when the terminal supports it: green for success,
purple for Content Intelligence and commands, cyan and blue for IDs and
addresses, yellow for warnings and unfinished work, red for failures. `--json`
output never has color. Set `NO_COLOR=1` to turn color off, or `FORCE_COLOR=1`
to force it.

## More

- The [CLI page of the docs](https://github.com/followanton/sleepwalker/blob/main/apps/docs/src/content/docs/cli/index.md)
  covers each command in more detail.
- The license is MIT. See [LICENSE](https://github.com/followanton/sleepwalker/blob/main/packages/cli/LICENSE).
