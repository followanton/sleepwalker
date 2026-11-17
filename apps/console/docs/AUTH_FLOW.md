# Authentication flow

## Overview

Email and password only. No OAuth, no MFA, no magic links. Implicit-grant
flow through Supabase Auth (`supabaseAuth` client in `src/lib/supabase.ts`).

Two primary flows:

1. **Sign-up**: email confirmation (when enabled), then automatic sign-in.
2. **Forgot password**: email with a code and a reset link, then a password
   reset form.

All email links are tagged with `?purpose=signup|recovery` so the console can
tell link scanners that consumed a token apart from errors the user caused.

## Files

- `src/components/AuthScreen.vue`: login and sign-up tabs, forgot-password
  form, "check your email" screen, 60 second client-side resend cooldown.
- `src/App.vue`: `onMounted` URL parsing, password reset modal, the
  `onAuthStateChange` listener, welcome toast.
- `src/lib/supabase.ts`: `supabaseAuth` (auth client) and `supabaseDb` (data
  client with a cached access token).

## Sign-up

### Email confirmation off

The local Supabase stack (`supabase/config.toml`) ships with
`enable_confirmations = false`. `signUp()` then returns a session right away:
`AuthScreen.vue` emits `authenticated` and the `SIGNED_IN` listener loads the
workspace. No confirmation screen is shown.

### Email confirmation on

1. The user submits email and password.
2. `supabaseAuth.auth.signUp({ ..., options: { emailRedirectTo: origin + '?purpose=signup' } })`.
3. The UI switches to "Verify your email" with a code field and a 60 second
   resend cooldown.
4. The user enters the code, or clicks the confirmation link.
5. A link click lands on `/?purpose=signup#access_token=...&type=signup`.
6. `onMounted` (App.vue):
   - sees `?purpose=signup` and no `error=` in the hash,
   - sets `signupConfirmedPending = true`,
   - strips `?purpose` with `history.replaceState` **while keeping
     `window.location.hash`** so the SDK can still read the tokens.
7. The Supabase SDK reads the hash, creates a session and fires `SIGNED_IN`.
8. `onAuthStateChange('SIGNED_IN')` stores the token and loads the profile and
   tests.
9. The welcome toast shows: "Welcome! Your email is confirmed."

### Link scanners

Some corporate mail scanners open links before the user does, which consumes
the one-time token.

1. The scanner opens the link, Supabase confirms the account and the scanner
   discards the redirect.
2. The user clicks the now expired link.
3. Supabase redirects to `/?purpose=signup#error=access_denied&error_code=otp_expired&...`.
4. `onMounted` sees `error=` in the hash and `purpose=signup` and sets
   `authError = "Your email is confirmed. Please sign in below."`.
5. The user lands on the login screen with that message and signs in.

## Password reset

1. On the login screen the user clicks "Forgot password?".
2. `supabaseAuth.auth.resetPasswordForEmail(email, { redirectTo: origin + '?purpose=recovery' })`.
3. The UI asks for the code from the email. Supabase sends it through the SMTP
   server configured for Auth (the local stack catches mail in its mail UI).
4. A link click lands on `/?purpose=recovery#access_token=...&type=recovery`.
5. `onMounted` strips `?purpose` (keeping the hash, as for sign-up) and opens
   the password reset modal when `type=recovery` is in the hash, before any SDK
   event fires.
6. The SDK creates a session and fires `PASSWORD_RECOVERY`.
7. `onAuthStateChange('PASSWORD_RECOVERY')` stores the token and opens the modal.
8. The user submits, `supabaseAuth.auth.updateUser({ password })` succeeds, a
   toast confirms it and the modal closes.
9. **Cancel:** "Go back" calls `handlePasswordResetCancel()`, which signs out
   (discarding the recovery session) and returns the user to the login screen.

An expired recovery link shows: "This password reset link has expired or has
already been used. Please request a new one."

## The `?purpose` parameter

On error redirects Supabase keeps only the error parameters in the hash. The
hash alone cannot tell a scanner-consumed sign-up from a stale recovery click.
Supabase keeps the **query string** on both success and error redirects, so
the console tags `emailRedirectTo` with `?purpose=...`.

### Redirect allowlist

Supabase Auth only redirects to allowed URLs. Add the console URL with a
wildcard that covers the query string, for example `http://localhost:3000/**`
in `additional_redirect_urls` (local stack) or in the redirect URL settings of
your Supabase project.

### Cleanup rule

`history.replaceState` must include `window.location.hash` in the new URL.
Dropping it removes the `access_token` before the SDK reads it, which produces
"Auth session missing!" on `updateUser`.

## Supabase SDK start-up order

The `GoTrueClient` constructor calls `initialize()` without awaiting it, and
`initialize()` waits for a lock before it reads `window.location.href`. Vue's
`onMounted` runs before that read, so URL changes made in `onMounted` are what
the SDK sees. That is why keeping the hash matters.

## `onAuthStateChange` handling (App.vue)

- `SIGNED_IN`: store the token, load the profile and tests, show the welcome
  toast if `signupConfirmedPending`. Skipped while the password reset modal is
  open.
- `PASSWORD_RECOVERY`: store the token and open the password reset modal.
- `TOKEN_REFRESHED`: update the cached access token.
- `SIGNED_OUT`: clear the token, profile, tests and flags.

User-scoped loaders capture an authenticated session generation before they
start and check it again before they commit UI state. Logout and account
changes invalidate that generation, so a late response for the previous
account cannot fill the next account's console.

## Console paths while logged out

Supported non-result paths stay in the address bar while the login screen is
shown and are applied after login. Result paths are session-only and fall back
to `/` when logged out, refreshed or opened directly. See
[CONSOLE_URLS.md](CONSOLE_URLS.md) for the allowlist and history rules.

## Security model

- Row level security protects every table the console reads or writes (see
  `supabase/migrations`).
- `supabaseAuth` owns `.auth.*`; `supabaseDb` runs queries with the cached
  access token. Keeping them apart prevents auth state conflicts.
- The session lives in `localStorage` (Supabase default) and survives closing
  the tab.
- Access token lifetime, refresh token rotation, password rules and mail
  templates are Supabase Auth settings (`supabase/config.toml` for the local
  stack).

## Hardening options

These are Supabase Auth settings or small console changes, not enabled by
default:

1. **CAPTCHA** on sign-up (Supabase supports hCaptcha and Turnstile).
2. **Leaked password protection** (Supabase can reject breached passwords).
3. **Password confirmation field** on sign-up, so a typo cannot lock a new
   account.
4. **Server-side resend cooldown.** The 60 second cooldown is client-only.
5. **OAuth sign-in** (Google, Microsoft) avoids the link scanner problem.
6. **MFA.** Supabase supports TOTP; the console does not show it yet.

## UX notes

`.auth-card` has `min-height: 460px` and `.password-reset-modal` has
`min-height: 440px`. Both keep the card from changing size between the login,
sign-up, confirmation and reset variants.

## Related docs

- [NOTIFICATIONS.md](NOTIFICATIONS.md): the top-center toast.
- `apps/docs/src/content/docs/self-hosting/supabase.md`: local stack and
  Supabase project setup.
