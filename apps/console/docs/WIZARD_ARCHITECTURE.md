# Test creation wizard architecture

This document describes the multi-step wizard flows for creating tests in Sleepwalker.

## Overview

Sleepwalker has two test types, each with its own wizard flow:

| Test Type | Steps | Purpose |
|-----------|-------|---------|
| **Content Intelligence (CI)** | 3 steps | Analyze page content, trends, opportunities |
| **AI Visibility (AC)** | 4 steps | Track brand presence in AI answers |

Both wizards are implemented in `CreateForm.vue` and share common styling and behavior patterns.

---

## Content Intelligence (CI) wizard

### Step flow

```
Step 1: Page & Market  →  Step 2: Settings  →  Step 3: Review
```

### Step details

| Step | Name | Fields |
|------|------|--------|
| 1 | **Page & Market** | URL, Market Context (Language, Country) |
| 2 | **Settings** | Test Frequency (Single/Daily/Weekly), Tags (max 5) |
| 3 | **Review** | Summary of all fields, Analyze button |

### State management

- `ciStep` (ref): Current step (1-3)
- `ciUrlError` (ref): URL validation error message
- `goToStep(n)`: Navigate to step n
- `nextStep()`: Validate and proceed to next step

---

## AI Visibility (AC) wizard

### Step flow

```
Step 1: Page & Market  →  Step 2: Settings  →  Step 3: AI Prompts  →  Step 4: Review
```

### Step details

| Step | Name | Fields |
|------|------|--------|
| 1 | **Page & Market** | URL, Brand Name, Market Context (Language, Country) |
| 2 | **Settings** | Competitors (max 10), AI Platforms, Test Frequency, Tags (max 5) |
| 3 | **AI Prompts** | Auto-generated prompts (editable) |
| 4 | **Review** | Summary of all fields, Create Test button |

### State management

- `acStep` (ref): Current step (1-4)
- `acUrlError`, `acBrandError` (refs): Validation error messages
- `goToAcStep(n)`: Navigate to step n
- `nextAcStep()`: Validate and proceed to next step

### AI platforms

The platform chips come from the engine's model catalog
(`GET /v1/visibility/models`, loaded by
`src/composables/useVisibilityPlatforms.ts`). The engine lists only platforms
with a configured provider key, so the wizard hides the others and drops them
from the selection. While the catalog is unknown (not loaded yet, or the
request failed) all four platforms stay visible. When no platform is
configured, step 2 explains which engine variables to set.

### Background prompt generation

When transitioning from Step 1 → Step 2:
1. `generatePrompts()` is called in the background
2. Prompts generate while user fills Step 2 fields
3. By the time user reaches Step 3, prompts are usually ready

**Idempotency**: `lastPromptGenParams` tracks `{ url, language, country }` to prevent redundant API calls when navigating back and forth.

---

## Market context (i18n)

### Locale detection

When a URL is entered, the system auto-detects locale from:

1. **Language subdomain** (e.g., `et.example.com` → Estonian/Estonia)
2. **Language-country path** (e.g., `/et-ee/` → Estonian/Estonia)
3. **Language path** (e.g., `/et/` → Estonian/Estonia)
4. **Country-code TLD** (e.g., `.ee` → Estonian/Estonia)

Implementation: `src/lib/localeDetection.ts`

### Domain-based reset

When the **domain** changes (not just path):
- Brand Name is re-extracted from new URL
- Market Context is re-detected
- Test Name is cleared
- Prompts are cleared (AC only)

This prevents stale data when switching between different sites.

### Manual override

If user manually selects a locale, `hasManuallySelectedLocale` flag prevents auto-detection from overwriting their choice (unless domain changes).

---

## Step indicators (UI)

Both wizards use identical step indicator styling:

| Property | Value |
|----------|-------|
| Circle size | 32px |
| Number font | 13px, weight 600 |
| Label font | 11px, weight 500 |
| Completed icon | Lucide `Check` (14px, stroke-width 3) |
| Active color | CI: `--ci-primary` (amber), AC: `#22c55e` (green) |

### CSS classes

- `.ci-steps`, `.ac-steps` - Container
- `.ci-step`, `.ac-step-indicator` - Step button
- `.ci-step-number`, `.ac-step-number` - Circle with number/check
- `.ci-step-label`, `.ac-step-label` - Text label below circle
- `.ci-step-line`, `.ac-step-line` - Connecting line between steps

---

## Form data structure

```typescript
interface FormData {
  testType: 'content_intelligence' | 'ai_citations'
  url: string
  brandName: string
  tags: string[]
  competitors: string[]
  language: string  // ISO 639-1 (e.g., 'en', 'de')
  country: string   // ISO 3166-1 alpha-2 (e.g., 'US', 'DE')
  aiPlatforms: string  // CSV of platform ids, e.g. 'perplexity,openai'
  prompts: string[]
  // ... scheduling fields
}
```

---

## Key files

| File | Purpose |
|------|---------|
| `src/components/CreateForm.vue` | Main wizard implementation |
| `src/components/ui/MarketSelector.vue` | Language/Country dropdown |
| `src/lib/marketOptions.ts` | Shared Language/Country options and display labels |
| `src/lib/localeDetection.ts` | URL-based locale detection |
| `src/lib/visibilityPlatforms.ts` | Platform list and catalog parsing |
| `src/lib/savedTests.ts` | Messages for failed saved test inserts, including the saved test limit |
