# Console URL contract

The console exposes a small exact-path allowlist. Test IDs, run IDs, domains,
prompts and result payloads never appear in a console URL.

## Supported paths

| Path | Authenticated behavior | Logged-out behavior |
|---|---|---|
| `/` | Console | Login |
| `/activity` | Activity logs | Login, then activity logs |
| `/usage` | Usage (credits) | Login, then usage |
| `/mcp` | MCP access | Login, then MCP access |
| `/api` | API access | Login, then API access |
| `/cli` | CLI access | Login, then CLI access |
| `/docs` | Docs | Login, then docs |
| `/new/content` | Content wizard | Login, then content wizard |
| `/new/visibility` | Visibility wizard | Login, then visibility wizard |
| `/results/content` | Session result, when history state is valid | Replace with `/` and show login |
| `/results/visibility` | Session result, when history state is valid | Replace with `/` and show login |

Unknown paths, nested result paths, direct result requests, result refreshes
and invalid or expired history entries are replaced with `/`. Route handling
never creates a test, starts a run or derives an API endpoint from URL input.
When the credit balance is empty, `/new/*` opens the usage page instead.

## Back and Forward

Result history contains only random, session-bound lookup values. The actual
authorized target stays in an in-memory registry. Logout, an account change or
a reload destroys that registry, so an old or fabricated history entry cannot
trigger a database or engine API lookup. The result Back control uses browser
history, so Forward restores a result only while the same authenticated
session and in-memory registry remain active.

History restoration passes an explicit per-call history mode. It must not
suppress unrelated user navigation while a request is pending. Every view,
wizard or result change invalidates previous result requests. Results commit
only while both their account session and navigation generation are current.

Obsolete account loaders return without changing the current account's tests,
loading flags or errors. The same session boundary applies to onboarding
completion, workspace retries and password recovery. Keep onboarding's
`testsLoaded` and load-error checks when changing these flows.

## Search engines and caching

Every console page uses `noindex, nofollow, noarchive`. Private console paths
are navigation state, not landing pages. Authenticated engine `/v1/` responses
use `Cache-Control: no-store`, and console requests to the engine also opt out
of caching.

Authentication and ownership checks, not CORS or opaque URLs, are the data
security boundary. Missing and foreign run IDs return the same 404 after auth.

## Hosting requirement

Any static host must rewrite unknown paths to `/index.html` (a rewrite, not a
redirect); the console then validates the exact path. The console image does
this in nginx (`docker/nginx.conf`):

```nginx
location / {
  try_files $uri /index.html;
}
```

Do not add wildcard API proxies or parameterized test or run routes.

## Regression checks

From `apps/console`, run `npm ci`, `npm test`, `npm run typecheck` and
`npm run build`. `src/App.navigation.test.ts` mounts the real app with
isolated service responses and stubs for unrelated heavy child components. It
covers delayed results, Forward restoration, account changes, onboarding,
password recovery, saved test creation and reruns, the saved test limit,
platform filtering and deleted history targets. Route parsing, the history
registry and session-scoped caches have separate tests.

`npm run test:browser` runs the Playwright tests in `tests/browser` against
the dev server with synthetic Supabase and engine responses (Chromium must be
installed with `npx playwright install chromium`). Before a release, also try
both result types, Back and Forward, direct paths, result refresh, login,
expired email links and the onboarding setup-page return at desktop and mobile
sizes. Navigation and history restoration must never start another run.
