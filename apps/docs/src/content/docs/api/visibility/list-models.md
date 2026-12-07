---
title: List visibility models
description: List available AI Visibility models, default selections, and credits per probe by platform.
---

Lists the AI models each visibility platform can run on your instance.

The response only includes platforms whose provider key is set on the engine:
`openai` needs `OPENAI_API_KEY`, `perplexity` needs `PERPLEXITY_API_KEY`,
`grok` needs `XAI_API_KEY` and `gemini` needs `GEMINI_API_KEY`. A run that asks
for a missing platform fails with `400` and the reason `platform_not_configured`.

Every platform has one default model, marked with `"default": true`. Runs that do not select a model use the default at that model's own credits per probe. Use this endpoint to build model pickers instead of hardcoding model IDs: the selectable set can change between releases, and requests that name a model outside this list are rejected when the run is created.

## Endpoint

```http
GET /v1/visibility/models
```

## Authentication

| Header | Required | Value |
|---|---:|---|
| `Authorization` | Yes | `Bearer $SLEEPWALKER_API_KEY` |

Required scope:

```text
runs:read
```

## Example request

```bash
curl -s http://localhost:8000/v1/visibility/models \
  -H "Authorization: Bearer $SLEEPWALKER_API_KEY"
```

The same request in Python and JavaScript:

```python title="Python"
import os

import requests

API = os.environ.get("SLEEPWALKER_API_BASE_URL", "http://localhost:8000")
HEADERS = {"Authorization": f"Bearer {os.environ['SLEEPWALKER_API_KEY']}"}

resp = requests.get(
    f"{API}/v1/visibility/models",
    headers=HEADERS,
)
resp.raise_for_status()
print(resp.json())
```

```javascript title="JavaScript"
const API = process.env.SLEEPWALKER_API_BASE_URL ?? "http://localhost:8000";
const resp = await fetch(`${API}/v1/visibility/models`, {
  headers: { Authorization: `Bearer ${process.env.SLEEPWALKER_API_KEY}` },
});
const data = await resp.json();
console.log(data);
```

## Response

```json
{
  "platforms": {
    "perplexity": [
      { "id": "sonar", "label": "Sonar", "default": true, "tier": "standard", "credits_per_probe": "1.00" }
    ],
    "openai": [
      { "id": "gpt-6-luna", "label": "GPT-6 Luna", "default": true, "tier": "standard", "credits_per_probe": "1.00" },
      { "id": "gpt-6.2-sol", "label": "GPT-6.2 Sol", "default": false, "tier": "latest", "credits_per_probe": "6.00" },
      { "id": "gpt-6.1-sol", "label": "GPT-6.1 Sol", "default": false, "tier": "prior", "credits_per_probe": "6.00" },
      { "id": "gpt-6.1-terra", "label": "GPT-6.1 Terra", "default": false, "tier": "standard", "credits_per_probe": "3.00" },
      { "id": "gpt-5.6-terra", "label": "GPT-5.6 Terra", "default": false, "tier": "prior", "credits_per_probe": "6.00" },
      { "id": "gpt-5.4-mini", "label": "GPT-5.4 mini", "default": false, "tier": "prior", "credits_per_probe": "1.00" }
    ],
    "grok": [
      { "id": "grok-4.3", "label": "Grok 4.3", "default": true, "tier": "prior", "credits_per_probe": "6.00" },
      { "id": "grok-4.7", "label": "Grok 4.7", "default": false, "tier": "latest", "credits_per_probe": "15.00" }
    ],
    "gemini": [
      { "id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash", "default": true, "tier": "standard", "credits_per_probe": "3.00" },
      { "id": "gemini-4-argon", "label": "Gemini 4 Argon", "default": false, "tier": "latest", "credits_per_probe": "4.00" },
      { "id": "gemini-3.6-flash", "label": "Gemini 3.6 Flash", "default": false, "tier": "prior", "credits_per_probe": "2.00" },
      { "id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash Lite", "default": false, "tier": "lite", "credits_per_probe": "1.00" }
    ]
  },
  "roles": {
    "perplexity": { "default": "sonar", "latest": "sonar", "prior": "sonar" },
    "openai": { "default": "gpt-6-luna", "latest": "gpt-6.2-sol", "prior": "gpt-6.1-sol" },
    "grok": { "default": "grok-4.3", "latest": "grok-4.7", "prior": "grok-4.3" },
    "gemini": { "default": "gemini-3.8-flash", "latest": "gemini-4-argon", "prior": "gemini-3.6-flash" }
  }
}
```

This example shows an instance with all four provider keys. Treat the response from your own instance as the source of truth: platforms can gain or lose selectable models, and a platform can offer only its default.

`credits_per_probe` is the weight of that specific model: the number of credits one probe on it uses. Heavier models use more credits per answer, roughly following what the provider charges for them. Always read the value from the response rather than inferring it from the tier: two models in the same tier can use different amounts. Entries with `default: true` are what runs use when nothing is selected. Their `credits_per_probe` applies like any other model's: 1 credit for the Perplexity and ChatGPT defaults, 3 for Gemini and 6 for Grok.

`tier` is a generation badge for grouping and role keywords, not a weight: `latest` (current flagship), `prior` (previous generation, useful as a comparable baseline when providers release new models), `lite` (budget models) or `standard` (baseline). A platform's default can carry a badge too: Grok's default is its `prior` model. Its weight is its own `credits_per_probe` like any other entry. Lite models may skip web search on some prompts and return fewer or no citations. They are the economical choice, not the most consistent one.

## Roles

The `roles` object is a complete `{platform: {default, latest, prior}}` table
that maps every role to a concrete model ID for every platform, with no gaps.
Roles may share a model: a platform with a single model (Perplexity) maps
`default`, `latest` and `prior` to the same ID, and a badged default fills its
own role (Grok's default is also its `prior`).

Role names are also accepted directly as model values when creating a run: `"models": {"openai": "latest"}` resolves to that platform's current latest model at creation time. The probe stores the resolved model ID, and the credits follow the resolved model, so a role that resolves to the default uses that default's own `credits_per_probe`.

Several models can share a tier (for example a superseded flagship kept for cross-version studies); the roles table names the one a keyword resolves to. Role keywords track the platform's current model for that slot and can change when the catalog updates. Pin an exact model ID when a study depends on a specific version.

## Using a model in a run

Pass a model per platform when creating a run. See [Create visibility run](create-run.md) for the `models` map (matrix mode), the probe `model` field (explicit probes), and how credits per model interact with partial funding.

## Errors

| Status | Meaning |
|---|---|
| `401` | Missing or invalid API key. |
| `403` | The API key is missing `runs:read`, or AI Visibility endpoints are turned off (`ENABLE_VISIBILITY_ACTION_ENDPOINTS=false`). |

API-key rate limits and temporary server errors are documented in [Errors](../../reference/errors.md).
