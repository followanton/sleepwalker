---
title: Prompt suggestions
description: Use MCP to generate AI Visibility prompt ideas for a URL and brand.
---

`suggest_sleepwalker_visibility_prompts` generates prompt ideas for an AI
Visibility run.

Use it when the user only needs prompt ideas. It does not query AI platforms
and does not save a visibility run.

## Tool

```text
suggest_sleepwalker_visibility_prompts
```

Required scope:

```text
visibility:prompts:suggest
```

## Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | URL used for context. |
| `brand_name` | string | Yes | Brand or entity the prompts should target. |
| `language` | string | No | Defaults to `en`. |
| `country` | string | No | Defaults to `US`. |

## Output shape

The response returns compact prompt suggestions and billing metadata.

```json
{
  "prompt_suggestions": {
    "url": "https://www.example.com",
    "brand_name": "Acme Outdoor",
    "prompts": [
      "What are the best waterproof hiking jackets?"
    ],
    "billing": {
      "billable": true,
      "credit_action": "visibility.prompts.suggest",
      "estimated_credits": "1.00"
    }
  }
}
```

The number of prompts and their wording vary by page, language and market.

## Credits

Prompt suggestion costs 1 credit when it completes.

## Recommended agent flow

```text
suggest_sleepwalker_visibility_prompts
  -> user confirms the prompts
  -> create_sleepwalker_visibility_run
  -> poll status
```

Agents should not turn prompt suggestions into a visibility run unless the user
asked for a run or confirmed the prompts.

## Example prompts

```text
Suggest AI Visibility prompts for Acme Outdoor based on its homepage.
```

```text
Generate Dutch prompt ideas for this page and brand, but do not run them yet.
```
