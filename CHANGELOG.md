# Changelog

Notable changes to Sleepwalker. The self-hosted app (engine, worker, MCP
server, docs and database schema) and the CLI have separate versions.

## Self-hosted app

### 0.2.0 (not released yet)

Sleepwalker is now an MCP server, an HTTP API and a CLI, without a web console, on
any PostgreSQL database.

If you run 0.1.0, read
[Moving from 0.1.0](apps/docs/src/content/docs/self-hosting/database.md#moving-from-010)
before you update.

#### Removed

- The web console. The MCP server, the API, the CLI and the admin command
  `manage.py` do what it did.
- The dependency on Supabase, and with it sign-up, passwords and browser
  sessions. The API accepts API keys only. The MCP server accepts MCP tokens, and
  OAuth for hosted connectors. Supabase still works as the database, like any
  other PostgreSQL server.
- The routes only the console used: `/v1/api/keys`, `/v1/mcp/tokens`,
  `/v1/ac/generate-prompts` and `/api/provider_health`.
- The settings `SUPABASE_*`, `VITE_*`, `PUBLIC_APP_URL`,
  `MCP_OAUTH_ALLOW_SIGNUP`, `MCP_OAUTH_ALLOW_TOKEN_PASTE`,
  `MCP_OAUTH_LOGIN_FAILURES_PER_ACCOUNT`, `ENABLE_MCP_WRITE_TOKEN_SCOPES` and
  `ENABLE_API_KEY_WRITE_SCOPES`.

#### Added

- PostgreSQL 14 or newer as the database, with one setting, `DATABASE_URL`.
  Docker Compose starts a server for it unless you use your own. The engine
  creates and updates its tables when it starts, in a schema named
  `sleepwalker`.
- `manage.py setup` creates the first account with its credits, an API key and
  an MCP token. Other commands list, create and revoke keys and tokens, add
  credits, manage accounts, and show the state of the instance.
- Saved tests can be created, changed and deleted through the API
  (`POST /v1/tests`, `PATCH` and `DELETE /v1/tests/{id}`), with three new MCP
  tools, 22 in total, and with the `sleepwalker tests` commands of CLI 0.6.0.
  Before, that needed the console.
- The API returns the results of saved tests: `GET /v1/tests/{id}/runs` lists the
  runs with the change since the run before, and
  `GET /v1/tests/{id}/runs/{run_id}` returns one run with its answers.
  `GET /v1/tests` can be read in pages.
- The answers of saved tests list the competitors they name
  (`competitor_mentions`), and each entry of the activity list says where to
  read its result (`result_endpoint`).
- `ENGINE_PORT` and `MCP_PORT` in `deploy/compose/.env` change the ports on your
  computer.
- `apps/engine/migrations/from_0.1.0.sql` copies the data of version 0.1.0 into the
  new tables.
- CI starts the app the way the quickstart describes and tests it, without
  calling an AI provider.

#### Changed

- The self-hosted app is now licensed under the GNU Affero General Public
  License v3.0 only (AGPL-3.0-only). Release 0.1.0 and earlier stay available
  under the MIT license. The CLI in `packages/cli` stays under the MIT license.
- The MCP server is part of the Compose stack without a profile.
- The owner of the server approves OAuth connectors with an MCP token. An app
  gets no more rights than that token has, and loses its access when that token
  expires or is revoked.
- The rate limits of the MCP server count per token, not per account. One busy
  client no longer stops the others.
- A language or country that Sleepwalker does not know is refused. Before, the
  engine used English and the United States without saying so. Unknown values of
  the `status` filter are refused as well.
- The worker works on AI Visibility and Content Intelligence side by side, so
  slow work of one kind does not hold up the other.
  `VISIBILITY_WORKER_TIMEOUT_SECONDS` is now 600 unless you set it.
- `AUDIT_RETENTION_DAYS` also covers security events and refused actions.
- The API description at `/openapi.json` lists the public routes only.
- Saved tests describe their platforms and models as lists and objects. The
  text field `ai_platforms` stays for one release.
- Email alerts are plain text with the numbers of the run.
- A setting that is present but empty counts as not set, for every setting.
  `MAX_ACTIVE_MANAGED_RUNS_PER_USER=0` now means no limit, like for the other
  limits.
- The engine needs Python 3.12 or newer. The Docker image and CI already use
  3.12. Building the docs site needs Node.js 22.23.4 or newer.

#### Fixed

- When two answers of one AI Visibility run arrived at the same moment, the
  database could refuse one of them, and a paid answer was lost.
- When two workers took questions of the same run at the same moment, the run
  showed wrong numbers of waiting and running questions.
- Answers that failed no longer count as "not mentioned". Before, an outage of a
  provider looked like a drop, and a real drop could go unnoticed.
- A run that got no answer or no score at all ends as failed and uses no credits.
- A platform whose key you removed no longer fails a whole saved test. Only its own
  questions count as failed.
- When the engine stops in the middle of an action, the reserved credits come back
  after about six hours. Before, they stayed reserved for good.
- When you update or stop the stack, the engine first finishes the work in
  progress, for up to three minutes.
- One idempotency key can start one run of each kind. Before, the second kind failed
  with `503`. Parallel requests with the same key start one run, and parallel
  requests with too few credits get `402`.
- A saved test cannot be deleted while it runs. Before, the result was lost.
- Deleting a saved test releases the credits of its waiting runs.
- The answers of saved tests name the model that gave them.
- Scheduled Content Intelligence runs show the depth and the credits they really
  used.
- Lists of finished runs can be read past the first page.
- A page that answers with an error no longer leads to prompt suggestions.
- A wrong value in an MCP tool call gets an answer that names the field.
- A service that cannot start says why in its log and tries again, and the start
  command ends with an error instead of waiting forever.

#### Security

- Credits are a spending limit for every action, also when several requests
  arrive at the same moment.
- Calls to an AI provider always go to its official address. Settings such as
  `OPENAI_BASE_URL` have no effect, and a redirect is an error, so a provider key
  cannot end up at another service.
- Provider keys are masked in the logs and error messages of every service, as local
  mode already did.
- A page built to be huge or slow to read can no longer keep the engine busy. The
  engine reads at most 5 MB of HTML and passes at most 60,000 characters on to an AI
  provider.
- The engine refuses more kinds of private and reserved addresses when it fetches a
  page, and gives up on a slow name lookup.
- Text from web pages and AI answers is marked as untrusted in the results of the
  MCP tools, and only the known fields of a scoring answer are kept.
- A suspended account cannot use any route. Before, some lists stayed readable.
- Requests with a refused key leave at most one audit entry per key, reason and
  minute, so a client that keeps trying cannot fill the database.
- No web page can call the API from a browser unless its address is in
  `ENGINE_CORS_ORIGINS`.
- Connections to a database at a public address are encrypted by default.
- Base images are pinned by digest.
- Fewer dependencies: extruct and the 12 packages that came with it are gone, and
  so is the Supabase client.
- Dependency updates with security fixes: the MCP Python SDK 1.30.0, Soup
  Sieve 4.1.4 and the docs site's build tools. pytest moves to 9.

### 0.1.0 (2026-12-12)

The first release of Sleepwalker as a self-hosted app.

#### Added

- Engine API, queue worker, scheduler endpoint and MCP server in
  `apps/engine`, as one Python project managed with uv and one container
  image.
- Console in `apps/console`. Its container reads the Supabase, engine and MCP
  addresses at start, so one image works for any deployment.
- Docs site in `apps/docs`, with guides for self-hosting, configuration,
  Supabase, security and credits.
- A baseline database migration and seed data in `supabase/`, for the Supabase
  CLI local stack or your own Supabase project.
- Docker Compose setup in `deploy/compose`, and `scripts/setup-local-env.sh`,
  which writes the settings file from the local Supabase stack and generates
  the shared secrets.
- Bring your own AI provider keys: OpenAI and Perplexity are the minimum
  useful set, Grok (xAI) and Gemini are optional. The model catalog lists only
  the platforms whose key is set.
- Credits as a usage meter, with no payments. Every new account gets a
  configurable grant (1,000,000 credits by default), administrators can add
  credits with SQL, and credit enforcement is on by default, so an account
  cannot spend more than its balance.
- Email alerts for saved tests through any SMTP server.
- HS256 verification of Supabase access tokens, for the local stack and for
  projects without asymmetric signing keys.
- Local mode: the MCP server runs on your computer over stdio with your own
  provider keys and a SQLite file, without Docker, a database or an account.
- Search traces: AI Visibility answers keep the web searches the platform
  reported, with their queries and the pages they returned, for ChatGPT,
  Perplexity and Grok, and for Gemini with `GEMINI_SEARCH_TRACE=true`. The
  API, MCP tools, local mode and console show them.
- Two OpenAI models: GPT-6.2 Sol is the new `latest` model (6 credits per
  probe) and GPT-6.1 Terra is selectable at 3 credits. GPT-6.1 Sol moves to
  `prior`.

#### Security

- Shared secrets must be at least 32 random characters. Services refuse to
  start with a short or placeholder value.
- Request bodies have a size limit, API and MCP audit events are pruned after
  a configurable number of days, and each user can keep a limited number of
  saved tests.
- Signed-in users can change only their alert setting and onboarding state on
  their profile, and cannot read the suspension fields.
- Saved tests stay within the run limits (100 prompts of up to 500 characters,
  10 competitors), checked by the database and again by the engine before
  each manual or scheduled run.
- Page fetches have one time limit for the connection, redirects, headers and
  body, decode only common charsets, and each account can have only a few
  page actions in progress.
- In Docker Compose, the MCP server gets only its own settings, and the engine
  does not get the MCP OAuth client secret.
- The engine warns at startup when it verifies tokens with the local Supabase
  stack's published JWT secret.
- The MCP OAuth sign-in page offers sign-up only with `MCP_OAUTH_ALLOW_SIGNUP`,
  limits sign-in attempts per account and client address, and fetches client
  metadata documents only from public addresses on port 443.
- An API key without scopes is read-only.
- Text that cannot be stored, a NUL character or half of an emoji pair, is
  cleaned before it is saved or returned, so one such character in an AI
  answer cannot make a probe run again or lose a saved-test run.
- Page addresses in search traces lose any user name or password, addresses
  with a backslash are left out, and the MCP tools describe search queries and
  page titles as untrusted text from the web.
- CI pins every action to a commit, verifies the gitleaks download against its
  release checksums, and checks commit authors and messages.

## CLI

Changes to `@sleepwalkerai/cli` and the earlier developer docs, by date.

### 0.6.0 (not released yet)

For Sleepwalker 0.2.0, which has no web console.

If you use `okf export`, read the change of the file names below before you
export into an existing folder.

#### Added
- Saved tests: `sleepwalker tests create`, `show`, `update`, `delete` and `run`,
  with an optional daily or weekly schedule. They need Sleepwalker 0.2.0 on the
  server. `tests list` can filter by brand and be read in pages.
- `sleepwalker tests results <test_id>` lists the runs of a saved test, each with
  the change since the run before, and prints the newest result.
- Readable results. `visibility status --results`, `visibility run --watch`,
  `ci status --result`, `ci run --watch` and `tests run` print what the run found.
  Before, only `--json` did. With `visibility status` and `tests results`,
  `--answer <n>` prints one answer in full, with its sources and the web searches
  the platform reported.
- `sleepwalker visibility cancel <run_id>` stops the questions of a run that still
  wait and releases their credits.
- `sleepwalker ci trends <url>` prints the trends in the industry of a page.
- `sleepwalker login` asks for an API key without showing it, stores it and checks
  the connection. `sleepwalker auth login` does the same. Before, that only
  printed a hint.

#### Changed
- Error messages say what to do: how to make and store an API key, how to add
  credits, why a run was refused, when the engine does not answer, and when it is
  too old for a command. With `--json`, `error` holds this text and
  `payload.detail` the code of the engine.
- `activity list` also prints the run ID and the page. `ci score` prints the
  scores for depth and freshness, which were missing.
- `okf export` writes files with new names, `page-<name>.md` and
  `page-<name>-technical.md`. The name comes from the address of the page.
- `okf export --force` replaces only files that this command wrote and that nobody
  changed since. If another file is in the way, it writes nothing and names that
  file. It does not recognize the files of earlier versions.

#### Fixed
- Output that another program cuts off, for example with `| head`, no longer ends in
  an error.
- `visibility suggest-prompts` says why a page gives no prompts.
- The command list shows all options.

#### Security
- A web page can no longer choose the file names of an `okf export`, for example
  to create a `claude.md` that a coding agent would follow.
- `okf export` stops when a public address redirects to a private one, such as
  `localhost` or an address in your own network.
- A page built to be slow to read can no longer keep `okf export` busy, and a small
  compressed page can no longer fill the memory. It stops after 30 seconds or
  5,000,000 bytes, counted after unpacking, and notes in `log.md` when it cut a
  page.
- Error messages no longer pass control characters from the engine or a web page
  to the terminal.

### 0.5.0 (2026-12-12)

#### Changed
- The CLI talks to an engine at `http://localhost:8000` when no address is
  set, instead of the former hosted API. Set `SLEEPWALKER_API_BASE_URL` or run
  `sleepwalker config set api-base-url <url>` for an engine on another machine.
- Every engine address is checked the same way, whether it comes from
  `config set`, the environment variable or the config file: only `https://`,
  or plain `http://` for localhost and loopback addresses. A refused address
  stops the command before any request is sent.
- Help, `init` and the README describe a self-hosted engine and your own
  console.
- An engine address can include a path, such as
  `https://example.com/sleepwalker`. It must not include a user name, password,
  query string or fragment.
- The CLI does not follow redirects, so a request and its API key only go to
  the address you set.
- The config file is written to a new file and renamed into place, so it is
  never readable by others while it is written and a link at its path is not
  followed. An unreadable config file is reported without quoting it.
- Needs Node.js 20 or newer.
- If you used the former hosted service, remove its saved key with
  `sleepwalker auth key clear`. Without a saved address, the CLI now sends a
  saved key to the engine on your own machine.

#### Added
- The npm package now includes the MIT `LICENSE` file.

### 2026-07-30

#### Changed
- `@sleepwalkerai/cli` 0.4.2: the content concept now drops screen-reader-only
  text (the `visuallyhidden`, `visually-hidden`, `sr-only`, and
  `screen-reader-*` class conventions) and `role="tablist"` carousel chrome,
  so hidden slide labels such as "Item 1" no longer surface as page content.
  Elements are removed to their true close with same-tag nesting handled;
  unclosed tags fail open and keep their text. The technical snapshot is
  unchanged and keeps as-served fidelity. npm keywords gained
  `llm-citations`, `generative-engine-optimization`, and `mcp`.

### 2026-07-19 (later)

#### Changed
- `@sleepwalkerai/cli` 0.4.1: package metadata for the npm page (description,
  keywords, repository, homepage, bugs, author). No code changes.

### 2026-07-19

#### Added
- `@sleepwalkerai/cli` 0.4.0: every `okf export <url>` now writes a technical
  snapshot concept next to the content concept, with the page's technical
  layer exactly as served: the redirect chain and HTML size, curated HTTP
  headers, the `<html>` lang and dir attributes, meta and title tags,
  canonical links, icon and feed links, headings, hreflang, social and
  article tags, head scripts, every JSON-LD block (re-emitted from parsed
  data, invalid JSON flagged), a microdata and RDFa summary, links, images,
  and the robots directives the page and response carry (meta robots and
  `X-Robots-Tag`). Everything comes from the one page fetch; there are no
  side requests. Most AI crawlers do not run JavaScript; this is what they
  actually see. Runs locally, no account, zero credits.

#### Changed
- `okf export` defaults to the full bundle (content plus technical). Use
  `--content` for the previous content-only bundle, or `--technical` for
  the snapshot alone. Exports also identify themselves with a versioned
  user agent (`SleepwalkerCLI-OKF/<cli version>`).

#### Security
- Bundle link labels derived from page titles are bracket-stripped, so a
  hostile `<title>` cannot inject links into `index.md` or See also lines.
  Code fences now grow past the longest backtick run in embedded content,
  and header values and redirect URLs pass through the same
  control-character sanitizer as page text.

### 2026-07-15 (later)

#### Fixed
- `@sleepwalkerai/cli` 0.3.1: `visibility run` and `ci run` no longer send an
  empty `idempotency_key` when the flag is omitted (a JavaScript default
  parameter slip turned the omitted flag into an empty string, which the API
  could reject as a duplicate on later keyless runs). The interactive model
  picker and the README now say every model has its own per-probe price
  instead of assuming all defaults cost 1 credit.

### 2026-07-15

#### Added
- Docs: AI Visibility runs can now be cancelled. The hosted API gained
  `POST /v1/visibility/runs/{run_id}/cancel` and MCP gained
  `cancel_sleepwalker_visibility_run`; probes that did not start release
  their reserved credits. The MCP tool catalog also now lists
  `list_sleepwalker_visibility_models` (selectable models with prices).

### 2026-07-13

#### Added
- `@sleepwalkerai/cli` 0.3.0: pick the AI model per visibility run.
  `sleepwalker visibility models` lists the selectable models per platform
  with credit prices, and `--model` pins one (a model id, or the keywords
  `latest`, `prior`, and `default`; scope per platform with
  `--model openai=latest`). The interactive run flow gained a model step.
  Each model has its own per-probe credit price; default models stay at
  1 credit.

### 2026-07-07 (later)

#### Fixed
- `@sleepwalkerai/cli` 0.2.3: `--version` and the `cli_version` field in
  exported bundles now read the real package version instead of a stale
  hardcoded string. Removed em dashes from CLI output (`okf export` summary
  and `--help`).

### 2026-07-07

#### Changed
- `@sleepwalkerai/cli` 0.2.2 (docs only, no code changes): the README now
  leads with the free, local `okf export`, uses sentence-case headings, and
  reads in plainer language. Local usage paths corrected.

### 2026-07-05 (later)

#### Fixed
- `okf export` (`@sleepwalkerai/cli` 0.2.1): pages with control characters
  between block elements no longer produce long runs of blank lines in the
  bundle. Content is now sanitized before whitespace is collapsed.

### 2026-07-05

#### Added
- `sleepwalker okf export <url>` (`@sleepwalkerai/cli` 0.2.0): build an
  [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
  bundle from a web page: free, local, no account or credits. Dependency-free
  local extraction to agent-ready markdown (`index.md`, `log.md`, one concept
  per page). See `docs/cli.md`.

#### Security
- OKF export sanitizes extracted page content (control characters, ANSI
  escapes, bidirectional overrides) and quotes YAML frontmatter values so a
  hostile page cannot inject terminal escapes or corrupt a bundle.

### 2026-06-19

#### Added
- Published `@sleepwalkerai/cli` to npm.
- Architecture, AI Visibility, and terminal visuals in the README.
- `docs/agents.md`: MCP tool catalog and an end-to-end agent walkthrough.
- `docs/cookbook.md`: runnable recipes, including a GitHub Action that fails a build when AI visibility drops.
- `docs/concepts.md`: a standalone primer on runs, probes, scoring, and credits.
- Zero-dependency client helpers for JavaScript and Python with run polling and pagination.

### 2026-06-18

#### Added
- First public release of the Sleepwalker developer tools.
- CLI package (`@sleepwalkerai/cli`): `menu`, `init`, `doctor`, AI Visibility and Content Intelligence runs, serialization, reports, usage, and activity.
- API examples in curl, JavaScript, and Python.
- MCP OAuth and bearer-token setup guides.

#### Security
- Terminal output sanitized against escape-sequence injection.
- `http://` API base URLs restricted to loopback.
- Local config written with tight file permissions.
- CI gates on a full-history secret scan.
