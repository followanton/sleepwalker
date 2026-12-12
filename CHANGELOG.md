# Changelog

Notable changes to Sleepwalker. The self-hosted app (engine, worker, MCP
server, console, docs and database schema) and the CLI have separate versions.

## Self-hosted app

### Unreleased

#### Changed

- The self-hosted app is now licensed under the GNU Affero General Public
  License v3.0 only (AGPL-3.0-only). Release 0.1.0 and earlier stay available
  under the MIT license. The CLI in `packages/cli` stays under the MIT license.

#### Security

- Dependency updates with security fixes: the MCP Python SDK 1.30.0, Soup
  Sieve 4.1.4, lxml-html-clean 0.4.7, DOMPurify 3.5.1 in the console, and the
  docs site's build tools. pytest moves to 9.
- The engine needs Python 3.12 or newer, because the fixed Soup Sieve release
  needs it. The Docker image and CI already use 3.12. Building the docs site
  needs Node.js 22.22 or newer.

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
