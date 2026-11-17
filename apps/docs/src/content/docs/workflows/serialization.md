---
title: Page serialization
description: Sleepwalker's normalized page extraction for agents and workflows.
---

Page serialization turns a URL into structured content that agents and
workflows can use.

## What it extracts

- Title and meta description.
- Headings.
- Main body copy.
- FAQ sections.
- Product, pricing and feature copy when it is visible on the page.
- Compact content chunks for agents.

Use it when you only need the normalized view of a page, without scoring,
trend discovery, prompt generation or a saved run.

## Scope

Serialization returns normalized page content. It does not return technical
audit data. For a local snapshot of the technical layer that AI crawlers see,
use the CLI's [OKF export](../cli/index.md#okf-export).

The engine fetches the page itself and only fetches public addresses. It
rejects `localhost`, private networks and cloud metadata addresses.

## Payload size

Serialized content comes back in bounded chunks. Request the next chunk with
`offset` when you need more, instead of asking for the whole page in one
response. See [Serialize content](../api/pages/serialize.md).
