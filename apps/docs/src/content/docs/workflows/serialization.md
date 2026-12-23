---
title: Page serialization
description: How Sleepwalker turns a page into normalized text for agents and scripts.
---

Page serialization turns the content of a page into plain, structured text. Use
it when an agent or a script needs to read a page without scoring it.

## What it extracts

- Title and meta description.
- Headings from H1 to H6.
- The first 2,000 words of the body text.
- Up to 40 link texts and up to 20 image descriptions.
- Open Graph title and description, when they differ from the page's own.

Content Intelligence, prompt suggestions and content scoring read a page in the
same way.

## What it leaves out

The engine reads the HTML that the server sends and does not run JavaScript.
Text that a page adds in the browser is missing.

Serialization returns no technical data. For a local copy of the technical layer
that AI crawlers see, use the [OKF export](../cli/index.md#okf-export) of the
CLI.

The engine fetches only public addresses. It refuses `localhost`, private
networks and cloud metadata addresses.

## Use it

- **MCP:** `serialize_sleepwalker_page_content`
- **CLI:** `sleepwalker page serialize https://www.example.com/jackets`
- **API:** [Serialize content](../api/pages/serialize.md)

A long page comes in parts. Request the next part with `offset`.

Each request uses 1 credit.
