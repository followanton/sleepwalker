# Sleepwalker docs style guide

This guide is for anyone who writes Sleepwalker documentation, UI copy or
release notes. It keeps the docs clear, consistent and honest.

## Voice

Write as a technically literate colleague who explains what happens, what it
means and what is still uncertain. Be calm, specific and plain.

- Lead with the fact, result, constraint or task. Skip the warm-up.
- Prefer concrete nouns and active verbs.
- Use `you` in instructions.
- Be candid about limits, failures and costs. Put a limitation next to the
  claim it qualifies.
- Write for an international audience. Avoid idioms, slang and culture-bound
  references.

## Plain language

Write for a reader aged 13 to 15 without watering down a technical claim. Aim
for a Flesch Reading Ease score of 60 to 70 in prose.
`npm run check:readability` prints an estimate for each page. The score is a
review signal, not a gate.

- Define a technical term at first use, then use it consistently.
- Keep one main idea in each sentence.
- Prefer a concrete subject and verb: `The worker claims five probes`, not
  `Five probes are claimed`.

Avoid copy that is:

- inflated: `revolutionary`, `world-class`, `best-in-class`;
- vague: `improves outcomes`, `drives impact`;
- falsely effortless: `simply`, `just`, `easy`, `seamlessly`;
- performatively friendly: `Let's dive in`, `You'll love`;
- needlessly academic: `leverages`, `utilizes`, `facilitates`, `in order to`.

Replace such words with the observable action, condition or result. Write
`The API rejects a request with insufficient credits before it queues work`,
not `The platform seamlessly optimizes your credit management`.

## Documentation

Documentation helps the reader complete a task or understand a contract. Write
in the present tense and the imperative:

- `Create an API key on the console's API screen.`
- `The request returns 402 when the account cannot fund the next probe.`

Name the exact screen, endpoint, field, response or consequence. Keep one
action per step. Explain a prerequisite before the step that needs it.

Every statement about how Sleepwalker behaves must match the code. Check the
implementation or run it before you document a behavior, and never describe
planned work as if it exists.

UI text states the state or action, not a narration of it: `Cancel run`, not
`Click here to cancel your current run`. Error messages say what failed, why
when known, and what to do next.

## Grammar and mechanics

Use US English.

### Punctuation

- Do not use em dashes, neither the `U+2014` character nor `--`. Use a period,
  comma, colon or parentheses. Most often, split the sentence.
- Do not use an en dash as a sentence break. Write ranges with `to`:
  `1 to 100`, `9 a.m. to 5 p.m.`
- Use a colon to introduce a list, an explanation or a sentence that follows
  from the first clause.
- Use one space after a period.

### Numbers and dates

- Spell out one through nine in prose; use figures for 10 and above.
- Always use figures for credits, measurements, percentages, ports, versions
  and technical values: `6 credits`, `port 8000`, `3 platforms`.
- Write dates as `November 17, 2026` in prose and `2026-11-17` in tables, APIs
  and file names.

### Capitalization and names

- Use sentence case for headings, navigation labels and button text.
  Capitalize only the first word and proper names.
- Capitalize product and feature names: Sleepwalker, AI Visibility, Content
  Intelligence, API, MCP, CLI, OAuth, Supabase, and AI platform names such as
  ChatGPT, Perplexity, Grok and Gemini.
- Write `the console` in lowercase when you mean the web app. Write screen
  names as they appear in the UI, in bold: **API**, **MCP**, **Usage**.
- Format endpoints, commands, file names, field names, environment variables,
  model IDs, status codes and values the reader types as code:
  `POST /v1/visibility/runs`, `402`, `SLEEPWALKER_API_KEY`.

### Links

- Link text describes the destination: `Read the credit lifecycle`, not
  `click here`.
- Link to other docs pages with relative `.md` paths so the links work on
  GitHub and on the site.

## Examples

- Use fictional data: the brand Acme Outdoor, the domains `example.com`,
  `example.org` and `example.net`, and fictional people.
- Never include real customers, brands, email addresses or IDs.
- Never include real keys or tokens. Use `$SLEEPWALKER_API_KEY` in headers and
  `sw_api_live_...` where a placeholder must show the key format.
- Use the local addresses of a default install: `http://localhost:3000` for the
  console, `http://localhost:8000` for the API and `http://localhost:8002/mcp`
  for MCP.

## Review checklist

- Does the first paragraph state the task or result?
- Is every statement about Sleepwalker's behavior checked against the code?
- Are commands, paths, variables and defaults exact?
- Are headings in sentence case?
- Are em dashes and `--` dashes absent from prose?
- Are all examples fictional and free of secrets?
- Do relative links point to existing pages? `npm run build` checks this.
