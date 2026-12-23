---
title: Prompt suggestions
description: Use MCP to get prompt ideas for AI Visibility tests from a page and a brand name.
---

`suggest_sleepwalker_visibility_prompts` reads a page and suggests up to five
prompts for an AI Visibility run or a saved test.

Use it when the user needs ideas. It does not ask the AI platforms for answers
about the brand, and it saves nothing.

## Tool

```text
suggest_sleepwalker_visibility_prompts
```

Required scope:

```text
visibility:prompts:suggest
```

It needs `OPENAI_API_KEY` on the server.

## Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Page to read for context. |
| `brand_name` | string | Yes | Brand or entity that the prompts are about. |
| `language` | string | No | Language of the prompts. Defaults to `en`. |
| `country` | string | No | Returned in the answer. It does not change the prompts. Defaults to `US`. |

## Output shape

```json
{
  "prompt_suggestion": {
    "url": "https://www.example.com",
    "brand_name": "Acme Outdoor",
    "language": "en",
    "country": "US",
    "prompts": [
      "What are the best waterproof hiking jackets?"
    ],
    "prompt_count": 1,
    "billing": {
      "billable": true,
      "credit_action": "visibility.prompts.suggest",
      "estimated_credits": "1.00"
    }
  }
}
```

When the site blocks the request, `prompts` is empty and the answer has
`blocked: true` with a `blocked_message`. When the site answers with a server
error, it has `site_error: true` with a `site_error_message`. When the page has
too little text, it has `prompt_generation_issue: true` with an `issue_message`.

## Credits

A call that returns prompts uses 1 credit. A page that is blocked, answers with
an error or has too little text uses none.

## Recommended agent flow

```text
suggest_sleepwalker_visibility_prompts
  -> the user chooses the prompts
  -> create_sleepwalker_visibility_run, or create_sleepwalker_test for a schedule
```

Agents should not turn suggestions into a run or a test before the user has
confirmed the prompts.

## Example prompts

```text
Suggest AI Visibility prompts for Acme Outdoor based on its homepage.
```

```text
Suggest Dutch prompts for this page and brand, but do not run them yet.
```
