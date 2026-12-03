---
title: Serialize content with MCP
description: Use MCP to extract Sleepwalker's normalized content view for a URL.
---

`serialize_sleepwalker_page_content` returns Sleepwalker's normalized content
view of a URL.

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

- page content extraction;
- visible headings and body content;
- normalized copy for agent analysis;
- a lightweight page view without scoring.

Do not use it when the user wants a Content Intelligence score, AI Visibility
prompt suggestions or a saved run. Use the narrower action that matches the
request.

## Inputs

| Input | Type | Required | Notes |
|---|---|---:|---|
| `url` | string | Yes | Public page URL to serialize. |
| `extraction_mode` | string | No | Optional extraction profile. Omit it unless instructed otherwise. |
| `max_chars` | integer | No | 1 to 25,000. Defaults to a bounded chunk. |
| `offset` | integer | No | Use it to page through long content. |

## Output shape

The response contains a `serialization` object:

```json
{
  "serialization": {
    "url": "https://www.example.com",
    "http_status": 200,
    "content_view": "## Page: ...",
    "content_view_offset": 0,
    "content_view_chars": 9025,
    "content_view_truncated": true,
    "next_offset": 1200,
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

## Credits

Page content serialization costs 1 credit when it completes. If the page is
blocked, unavailable or rejected before work starts, no credits are used.

See [MCP credits](../reference/credits.md) for the `billing` fields.

## Pagination

If `content_view_truncated` is `true`, call the tool again with
`offset: next_offset`.

Example:

```text
Fetch the next page serialization chunk using next_offset.
```

Agents should not request the largest possible chunk unless the user needs it.

## Example prompt

```text
Serialize https://www.example.com and summarize the page structure.
```

## Common errors

| Error | Meaning |
|---|---|
| Missing `url` | The tool requires a URL. |
| Invalid `extraction_mode` | Omit the field or use a supported profile. |
| Insufficient credits | The account needs more credits. |
| Page blocked | The target site blocked or denied the fetch. |
| Unsafe URL | The URL points to `localhost`, a private network or another address the engine does not fetch. |
