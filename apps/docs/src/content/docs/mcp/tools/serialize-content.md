---
title: Serialize content with MCP
description: Use MCP to read a page the way Sleepwalker reads it, as normalized text.
---

`serialize_sleepwalker_page_content` returns the content of a page as plain,
structured text: title, description, headings, body text, link texts and image
descriptions.

Use it when the agent needs to see what is on a page before it decides what to
do next.

## Tool

```text
serialize_sleepwalker_page_content
```

Required scope:

```text
pages:content:serialize
```

## When to use it

Use this tool when the user asks for:

- the text or the structure of a page;
- the content an AI crawler sees on a page;
- normalized text for the agent's own analysis.

For a score or recommendations, use the [Content Intelligence
tools](content-intelligence.md). For prompt ideas, use [prompt
suggestions](prompt-suggestions.md).

## Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Address of a public page. |
| `max_chars` | integer | No | 1 to 25,000. Defaults to 12,000. |
| `offset` | integer | No | Where to continue in a long page. Defaults to 0. |
| `extraction_mode` | string | No | Leave it out. The server fetches the HTML once and does not run its scripts, whatever the value is. |

## Output shape

The response contains a `serialization` object:

```json
{
  "serialization": {
    "url": "https://www.example.com",
    "http_status": 200,
    "content_view": "## Page: ...",
    "content_view_offset": 0,
    "content_view_chars": 21840,
    "content_view_truncated": true,
    "next_offset": 12000,
    "billing": {
      "billable": true,
      "credit_action": "pages.content.serialize",
      "estimated_credits": "1.00",
      "credits_enforced": true,
      "reason": "content_serialization_completed",
      "status": "settled",
      "action_decision_id": "9c2d4e6f-0000-4000-8000-000000000015",
      "reserved_credits": "1.00",
      "settled_credits": "1.00",
      "released_credits": "0.00"
    }
  }
}
```

[Page serialization](../../workflows/serialization.md) describes what the text
contains and what it leaves out.

When the site blocks the request, the answer has `blocked: true` with a
`blocked_message` instead of the content. When the page has too little text, it
has `serialization_issue: true` with an `issue_message`.

## Long pages

When `content_view_truncated` is `true`, call the tool again with `next_offset`
as the `offset`. Each call fetches the page again and uses 1 credit, so an agent
should stop when it has what it needs.

## Credits

Each call that returns content uses 1 credit. A page that is blocked, empty or
not reachable uses none.

See [MCP credits](../reference/credits.md) for the `billing` fields.

## Example prompt

```text
Serialize https://www.example.com and summarize the page structure.
```

## Common errors

| Error | Meaning |
|---|---|
| `Unsafe or unsupported URL` | The address points to `localhost`, a private network or something else that the server does not fetch. |
| `insufficient_credits` | The balance of the account does not cover the call. |
| `too_many_active_actions` | Too many page actions run at the same time. See [Rate limits](../reference/limits.md#rate-limits). |
| `Page extraction failed` | The server could not fetch or read the page. |
