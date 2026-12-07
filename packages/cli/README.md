# Sleepwalker CLI

`@sleepwalkerai/cli` is the command-line client for a Sleepwalker engine that
you run yourself.

Most commands are a thin client. They send a request to the API of your engine
and print the answer. The work runs on the engine, with your AI provider keys,
and the runs you start show up in your console.

One command needs no engine. `okf export` runs entirely on your machine, with
no account, no API key and no credits.

The engine is part of the full Sleepwalker app. The
[repository README](https://github.com/followanton/sleepwalker#readme) explains
how to run it. Local mode runs only the MCP server, so it has no engine for the
CLI to reach.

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

Create a key on the **API** screen of your console, at `http://localhost:3000`
on a default install. Copy it right away, because the console shows it once.
Then store it and check the connection:

```bash
sleepwalker auth key set sw_api_live_...
sleepwalker doctor
```

The key goes into `~/.sleepwalker/config.json`, which the CLI creates with file
mode `600`. In a CI job or a short-lived shell, set `SLEEPWALKER_API_KEY`
instead. It wins over the stored key. `sleepwalker auth key show` prints the
masked key, and `sleepwalker auth key clear` removes the stored one.

`doctor` checks the address, the key and one authenticated request to your
engine. Then it prints your available and used credits. `sleepwalker init`
prints a setup checklist and sends nothing.

### Upgrade from 0.4

Version 0.5.0 changed the default address to `http://localhost:8000`. An
address that an earlier version stored still wins over the default. To check
it, run `sleepwalker config show`. To remove it, run
`sleepwalker config clear api-base-url`. A key from another Sleepwalker
instance does not work on your engine. Create a new key in your console and
store it as shown above.

## Commands

`sleepwalker commands` prints the command reference. In a terminal,
`sleepwalker menu` opens an interactive menu. Add `--json` to print the raw
response of the engine, for use in scripts.

These commands only read, and use no credits:

```bash
sleepwalker credits
sleepwalker activity list --limit 10
sleepwalker tests list --type ai_citations
sleepwalker reports by-url https://www.example.com
sleepwalker visibility list --limit 20
sleepwalker ci list --limit 20
```

These commands do work on the engine, and use credits:

```bash
sleepwalker page serialize https://www.example.com --max-chars 4000
sleepwalker visibility suggest-prompts https://www.example.com --brand "Acme Outdoor"
sleepwalker ci score https://www.example.com
sleepwalker ci run https://www.example.com --depth full --watch
```

`ci score` scores a page without saving a run. `ci run` saves a Content
Intelligence run that also appears in your console. `--depth` is `full` or
`score`. `sleepwalker ci status <run_id>` prints a summary of a saved run. Add
`--result --json` to get the full result.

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
- `--watch` polls until the run ends. It stops after 15 minutes with an error
  that names the status command to run later. Change the limit with
  `--max-wait-seconds`.
- `--idempotency-key` makes a script safe to retry. A second request with the
  same key returns the first run and does not create another one.

`sleepwalker visibility status <run_id>` prints a summary of a run. Add
`--results --json` to get the answers and citations.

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
a model ID from that list. Each model uses its own number of credits per probe. To see which
model gave an answer, run
`sleepwalker visibility status <run_id> --results --json`.

## OKF export

`sleepwalker okf export <url>` fetches one page and writes an
[Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
bundle to a local folder: Markdown files that AI agents can read. It contacts
only the page you name and the addresses that page redirects to. It never
contacts an engine.

```bash
sleepwalker okf export https://www.example.com
sleepwalker okf export https://www.example.com --content
sleepwalker okf export https://www.example.com --technical
sleepwalker okf export https://www.example.com --out ./example-bundle --force
```

By default the bundle holds two concepts, next to `index.md` and `log.md`:

- The page content as Markdown.
- A technical snapshot: meta tags, structured data, HTTP headers, the redirect
  chain and robots directives, as the server sent them. Most AI crawlers do not
  run JavaScript, so this is what they see.

| Flag | Meaning |
|---|---|
| `--content` | Write only the content concept. |
| `--technical` | Write only the technical snapshot. |
| `--out <dir>` | Output folder. Defaults to `./<host>-okf`, for example `./example.com-okf`. |
| `--force` | Write into a folder that is not empty. |
| `--json` | Print a summary of what was written. |

Put flags after the URL. A fetch times out after 30 seconds. The export removes
control characters, ANSI escapes and bidirectional overrides from the page
text. It cuts a page that is longer than 5,000,000 characters and notes that in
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
