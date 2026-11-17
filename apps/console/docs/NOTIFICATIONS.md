# Notifications and toasts

One shared toast instance shows success, error and information messages. It
is rendered once in `App.vue` at the top of the app tree.

## Architecture

**One DOM element, one state pair, two entry points.**

- State (in `App.vue`):
  - `showNotification: Ref<boolean>`: visibility flag bound to `v-if`.
  - `notificationMessage: Ref<string>`: current message text.
- DOM element: a single `<div class="notification">` wrapped in
  `<Transition name="slide">`, so mount and unmount animate through CSS classes.
- Entry points:
  1. **`showToast(message: string)`** (preferred): shows the message for 3s.
  2. **`setNotification(message, durationMs)`**: for other durations.

Both share one timer: every call cancels the previous hide before scheduling a
new one, so a short toast cannot hide a longer message that replaced it.

Child components (for example `TestHeader.vue`) cannot call `showToast`
directly. They emit a `showToast` event, which `App.vue` binds with
`@showToast="showToast"`.

## UI behavior

- **Position**: fixed, top center (`top: 12px; left: 50%`), above the user
  menu so it never overlaps other top-right controls.
- **Shape**: rounded pill (`border-radius: 999px`), padding `10px 20px`,
  `font-size: 13px`, `font-weight: 500`.
- **Overflow**: `max-width: calc(100vw - 48px)` with `text-overflow: ellipsis`,
  so long messages truncate instead of running off screen.
- **Motion**: slides down from `translate(-50%, -150%)` to `translate(-50%, 0)`
  over 300 ms ease-out. `-150%` clears the top edge fully before the toast
  appears.
- **Stacking**: `z-index: 1000`.
- **Styles**: `src/assets/css/index.css` (`.notification`, `@keyframes slideIn`)
  and `src/App.vue` (`.slide-enter-*` and `.slide-leave-*`). Both use the same
  transform states so the keyframe and the Vue transition agree.

## Trigger catalog

### Success and confirmation

| Trigger | Message | Duration |
|---|---|---|
| Copy CI or AC report | `✓ Report copied to clipboard` | 3s |
| Copy CI or AC Markdown | `✓ Markdown copied to clipboard` | 3s |
| Rename a test | `✓ Test name updated` | 3s |
| Update test tags | `✓ Tags updated` | 3s |
| Delete all tests for a domain | `Deleted N test(s) for [domain]` | 3s |
| Password reset complete | `✅ Password updated successfully!` | 5s |
| Create test | `Test created` | 3s |
| Create test, single run | `Starting run...` | 2s |
| Create test, scheduled | `Scheduled [mode]. Running first test now...` | 3s |

### Errors

| Trigger | Message | Duration |
|---|---|---|
| Saved test limit reached | `You have reached the saved test limit on this instance...` (also shown on the wizard's review step) | 8s |
| Create test failure | `Failed to create test` | 3s |
| Run test failure | engine error or `Run failed to start. Please try again.` | 5s |
| Not enough credits | `Not enough credits. Required: X. Available: Y...` | 7s |
| Update run frequency failure | `Failed to update run frequency.` | 4s |
| Update alert threshold failure | `Failed to update alert threshold.` | 4s |
| Update test name failure | `Failed to update test name.` | 4s |
| Update tags failure | `Failed to update tags.` | 4s |
| Delete tests failure | `Failed to delete tests` | 3s |

## Diagnostic listener (AI Visibility, console only)

A `watch(testResult, ...)` in `App.vue` runs whenever `testResult` is
reassigned (a live run or a refetch through the `selectedTest` watcher) and the
selected test is an `ai_citations` test with status `completed`. It detects
broken or incomplete result shapes and logs them. **No toast is shown.**
Developers can open the browser console and filter for `[AC-DIAG]`.

| Case | Condition | Log level |
|---|---|---|
| A | `summary.total_prompts > 0` but `results[]` is empty | `console.error` |
| B | results exist but none has a `prompt` | `console.error` |
| C | results exist but none has a known platform tag | `console.error` |
| D | results exist but have no citations and no body mentions | `console.info` |

Each log includes `testId`, `status`, `summary`, `resultsCount`, `platforms[]`
and `caKeys[]`. Case B also includes `firstResult`.

Case A points to a mismatch between what the engine wrote and what the
database returned. Case B points to corrupt persistence. Case C explains
results that render blank on the "All" tab (no platform tag means no bucket).
Case D is usually legitimate (the AI answered without citing sources), so it
logs at `info`. Production builds drop `console.*` calls.

## Design decisions

- **Single instance, no stacking.** A new toast replaces the current one. The
  app rarely triggers two toasts in quick succession.
- **No severity styling.** Success, error and information look the same.
  Messages use prefix glyphs (`✓`, `⚠`, `❌`) where it helps. A future change
  could add `.notification--error` and `.notification--success` modifiers.

## Adding a toast

```ts
// In App.vue, or any function with access to showToast
showToast('✓ Thing happened')

// From a child component: declare the emit
const emit = defineEmits<{ (e: 'showToast', message: string): void }>()
emit('showToast', '✓ Thing happened')
// In App.vue, bind @showToast="showToast" on the child component
```

For other durations, call `setNotification(message, durationMs)` in `App.vue`.
