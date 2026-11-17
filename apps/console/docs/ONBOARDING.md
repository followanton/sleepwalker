# Infrastructure onboarding

## Audience

The onboarding appears after a successful account load when all of these are
true:

- The profile has not completed the current onboarding version.
- The account has no saved tests.
- The account has no active API keys.
- The account has no active MCP connections.

Loading errors never count as an empty account. The console shows a retry
state instead.

## Flow

1. Explain AI Visibility, Content Intelligence and the available access paths.
2. Link to the MCP, API and CLI setup screens.
3. Show the current credit balance ("Unlimited" for very large grants), explain
   that credits measure usage on this instance and link to the credits page of
   the documentation. There is no purchase step: an administrator grants
   credits.

API and CLI use API keys. MCP uses OAuth or a separate bearer token. The
onboarding does not create credentials or handle raw secrets.

"Get started" on the last step updates `profiles.onboarding_version`. If that
update fails, the error stays visible and the user can try again.

## Versioning

`CURRENT_ONBOARDING_VERSION` lives in `src/lib/onboarding.ts`. Increase it only
when accounts should see a materially new onboarding flow. Do not use the
version as an authorization or billing signal.
