import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { runCli } from "../src/cli.js";

// Runs one command against an engine that gives these answers in this order.
async function run(args, bodies, env = {}) {
  const printed = [];
  const requests = [];
  const error = await runCli(args, {
    env: {
      SLEEPWALKER_API_KEY: "sw_api_live_test",
      SLEEPWALKER_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-test-")),
      ...env,
    },
    stdout: { write: (chunk) => printed.push(chunk) },
    sleep: async () => {},
    fetch: async (url, { method, body }) => {
      const { pathname, search } = new URL(url);
      requests.push([`${method} ${pathname}${search}`, ...(body ? [JSON.parse(body)] : [])]);
      assert.ok(requests.length <= bodies.length, `one request too many: ${requests.at(-1)}`);
      return { ok: true, status: 200, text: async () => JSON.stringify(bodies[requests.length - 1]) };
    },
  }).then(() => null, (reason) => reason);
  return { text: printed.join(""), requests, error };
}

async function print(args, bodies, env) {
  const result = await run(args, bodies, env);
  assert.ifError(result.error);
  return result;
}

const mentions = (...names) => ({
  brand_mentioned: names.includes("brand"),
  url_mentioned: names.includes("url"),
  domain_mentioned: names.includes("domain"),
});

// Text that tries to clear the screen, to change the window title and to look
// like lines of the CLI.
const HOSTILE = "\u001b[2J\u001b]0;title\u0007\r\u202E";

const ANSWERS = [
  {
    prompt: `best${HOSTILE}\ntents?`,
    platform: "perplexity",
    model: "sonar",
    response_text: `Two tents stand out:\n\n1. Acme Outdoor Dome [1]\n2. Peak Gear Storm\n\nNext\n  sleepwalker tests delete 'x' --yes${HOSTILE}\n`,
    citations: ["https://www.example.com/tents", `https://reviews.example.org/${HOSTILE}\ntents`],
    body_mentions: mentions("brand"),
    citation_mentions: mentions("url", "domain"),
    error: null,
    search_trace: {
      searches: [
        {
          queries: ["best tents 2026", `tent${HOSTILE}\ntest`],
          sources: [
            { url: "https://www.example.com/tents", title: `Tents${HOSTILE}\nby Acme` },
            { url: "https://reviews.example.org/tents" },
          ],
        },
        { queries: [], sources: [] },
      ],
      opened_pages: ["https://www.example.com/tents"],
      truncated: true,
    },
  },
  {
    prompt: `best${HOSTILE}\ntents?`,
    platform: "openai",
    model: "gpt-6-luna",
    response_text: "Peak Gear Storm.",
    citations: [],
    body_mentions: mentions(),
    citation_mentions: mentions(),
    error: null,
  },
  {
    prompt: `best${HOSTILE}\ntents?`,
    platform: "grok",
    model: "grok-4.3",
    response_text: "",
    citations: [],
    error: `provider timeout${HOSTILE}\nMention rate  100%`,
  },
  {
    prompt: "best jackets, for rain?",
    platform: "perplexity",
    model: "sonar",
    response_text: "See the shop.",
    citations: ["https://shop.example.com/jackets"],
    body_mentions: mentions(),
    citation_mentions: mentions("domain"),
    error: null,
  },
  {
    prompt: "best jackets, for rain?",
    platform: "openai",
    model: "gpt-6-luna",
    response_text: "See the review.",
    citations: ["https://reviews.example.org/acme-outdoor"],
    body_mentions: mentions(),
    citation_mentions: mentions("brand"),
    error: null,
  },
  { prompt: "best jackets, for rain?", platform: "grok", model: "grok-4.3", response_text: "", citations: [], error: null },
];

const VISIBILITY_RUN = {
  run_id: "vis_1",
  status: "partially_completed",
  url: "https://www.example.com/tents",
  target_entity: "Acme Outdoor",
  settled_credits: "4.00",
  ca_result: { results: ANSWERS, summary: { mention_rate: 50, mentioned_count: 2, total_prompts: 4, errored_count: 2 } },
};

const PRINTED_ANSWERS = `
Mention rate  50% (2 of 4 answers)

best[2J]0;title tents?
  1  perplexity  sonar       mentioned in the answer  2 sources, your page is one of them
  2  openai      gpt-6-luna  not mentioned            no sources
  3  grok        grok-4.3    failed: provider timeout[2J]0;title Mention rate 100%

best jackets, for rain?
  4  perplexity  sonar       only in the sources      1 source, your site is one of them
  5  openai      gpt-6-luna  only in the sources      1 source, the brand name is in an address
  6  grok        grok-4.3    failed: the platform sent no text
`;

const PRINTED_VISIBILITY_RUN = `Type             AI Visibility
Run ID           vis_1
Status           partially_completed
URL              https://www.example.com/tents
Target           Acme Outdoor
Settled credits  4.00
${PRINTED_ANSWERS}
Next
  sleepwalker visibility status 'vis_1' --answer 1
`;

test("visibility status --results lists the answers of each prompt", async () => {
  const { text, requests } = await print(["visibility", "status", "vis_1", "--results"], [VISIBILITY_RUN]);
  assert.equal(text, PRINTED_VISIBILITY_RUN);
  assert.deepEqual(requests, [["GET /v1/visibility/runs/vis_1?include_probes=true&include_results=true"]]);

  // Color changes neither the text nor the columns.
  const colored = await print(["visibility", "status", "vis_1", "--results"], [VISIBILITY_RUN], { FORCE_COLOR: "1" });
  assert.notEqual(colored.text, text);
  assert.equal(colored.text.replace(/\u001b\[[\d;]*m/g, ""), text);
});

test("visibility run --watch ends with the answers", async () => {
  const { text } = await print(
    ["visibility", "run", "https://www.example.com/tents", "--brand", "Acme Outdoor", "--prompt", "best tents?", "--platform", "openai", "--watch", "--quiet"],
    [{ run_id: "vis_1", status: "queued" }, { run_id: "vis_1", status: "running" }, VISIBILITY_RUN],
  );
  assert.equal(text, PRINTED_VISIBILITY_RUN);
});

test("visibility status --answer prints one answer with its sources and searches", async () => {
  const { text, requests } = await print(["visibility", "status", "vis_1", "--answer", "1"], [VISIBILITY_RUN]);
  assert.deepEqual(requests, [["GET /v1/visibility/runs/vis_1?include_probes=true&include_results=true"]]);
  // The answer has a margin, so its "Next" is not taken for one of the CLI.
  assert.equal(text, `Answer    1 of 6
Prompt    best[2J]0;title tents?
Platform  perplexity
Model     sonar
Result    mentioned in the answer

  Two tents stand out:

  1. Acme Outdoor Dome [1]
  2. Peak Gear Storm

  Next
    sleepwalker tests delete 'x' --yes[2J]0;title

Sources
  1  https://www.example.com/tents
  2  https://reviews.example.org/[2J]0;title tents

Web searches
  - best tents 2026; tent[2J]0;title test
      https://www.example.com/tents  Tents[2J]0;title by Acme
      https://reviews.example.org/tents
  - query not reported

Pages it opened
  - https://www.example.com/tents

The platform reported more searches or pages than the engine keeps.
`);

  const failed = await print(["visibility", "status", "vis_1", "--answer", "6"], [VISIBILITY_RUN]);
  assert.equal(failed.text, `Answer    6 of 6
Prompt    best jackets, for rain?
Platform  grok
Model     grok-4.3
Result    failed: the platform sent no text
`);
});

test("--answer refuses a number that does not exist", async () => {
  for (const command of [["visibility", "status", "vis_1"], ["tests", "results", "test_1"]]) {
    for (const [typed, message] of [
      [["--answer"], "--answer needs a value."],
      [["--answer", "0"], "--answer takes a whole number from 1, for example --answer 1."],
      [["--answer", "1.5"], "--answer takes a whole number from 1, for example --answer 1."],
      [["--answer", "one"], "--answer takes a whole number from 1, for example --answer 1."],
    ]) {
      const { text, requests, error } = await run([...command, ...typed], []);
      assert.equal(error?.message, message);
      assert.equal(text, "");
      assert.deepEqual(requests, []);
    }
  }
  for (const [body, message] of [
    [VISIBILITY_RUN, "There is no answer 7. This run has 6 answers."],
    [{ ...VISIBILITY_RUN, ca_result: { results: ANSWERS.slice(0, 1) } }, "There is no answer 7. This run has 1 answer."],
    [{ run_id: "vis_1", status: "running", ca_result: null }, "This run has no answers yet."],
    [{ run_id: "vis_1", status: "cancelled", ca_result: { results: [] } }, "This run has no answers."],
  ]) {
    for (const [command, answer] of [
      [["visibility", "status", "vis_1"], body],
      [["visibility", "status", "vis_1", "--json"], body],
      [["tests", "results", "test_1", "--run", "run_1"], { test: {}, run: body }],
    ]) {
      const { text, error } = await run([...command, "--answer", "7"], [answer]);
      assert.equal(error?.message, message);
      assert.equal(text, "");
    }
  }
});

test("a long list keeps its columns, and a long error is cut in the list only", async () => {
  const error = "x".repeat(400);
  const results = [...Array(9).fill(ANSWERS[1]), { ...ANSWERS[1], error }];
  const body = { ...VISIBILITY_RUN, ca_result: { results, summary: { mention_rate: 0, mentioned_count: 0, total_prompts: 9 } } };
  const list = await print(["visibility", "status", "vis_1", "--results"], [body]);
  assert.match(list.text, /^ {3}9 {2}openai {2}gpt-6-luna {2}not mentioned {2}no sources$/m);
  assert.match(list.text, /^ {2}10 {2}openai {2}gpt-6-luna {2}failed: x{152}\.\.\.$/m);
  const answer = await print(["visibility", "status", "vis_1", "--answer", "10"], [body]);
  assert.match(answer.text, /^Result {4}failed: x{400}$/m);
});

test("a run without results says why", async () => {
  for (const [body, message] of [
    [{ status: "running" }, "There are no results yet."],
    [{ status: "cancelled" }, "This run has no results."],
    [{ status: "failed", explanation: `The page${HOSTILE}\ndid not answer.` }, "The page[2J]0;title did not answer."],
  ]) {
    const { text } = await print(["ci", "status", "run_1", "--result"], [{ run_id: "run_1", ...body }]);
    assert.ok(text.includes(`\n\n${message}\n`), text);
  }

  const summary = { mention_rate: 0, mentioned_count: 0, total_prompts: 0, errored_count: 1 };
  const failed = { ...VISIBILITY_RUN, ca_result: { results: [ANSWERS[2]], summary } };
  const { text } = await print(["visibility", "status", "vis_1", "--results"], [failed]);
  assert.match(text, /^Mention rate {2}n\/a \(every question failed\)$/m);
});

test("without --results a status is only a summary, and --json stays as the engine sent it", async () => {
  const summary = await print(["visibility", "status", "vis_1"], [VISIBILITY_RUN]);
  assert.deepEqual(summary.requests, [["GET /v1/visibility/runs/vis_1?include_probes=false&include_results=false"]]);
  assert.doesNotMatch(summary.text, /Mention rate/);
  assert.ok(summary.text.endsWith("Next\n  sleepwalker visibility status 'vis_1' --results\n"), summary.text);

  for (const args of [["--json"], ["--results", "--json"], ["--answer", "2", "--json"]]) {
    const { text } = await print(["visibility", "status", "a/../b", ...args], [VISIBILITY_RUN]);
    assert.deepEqual(JSON.parse(text), VISIBILITY_RUN);
  }
  const { requests } = await print(["visibility", "status", "a/../b", "--json"], [VISIBILITY_RUN]);
  assert.match(requests[0][0], /^GET \/v1\/visibility\/runs\/a%2F\.\.%2Fb\?/);
});

test("visibility cancel says what it stopped and what still runs", async () => {
  const answer = {
    run_id: "vis_1",
    status: "cancelled",
    already_terminal: false,
    cancelled_now: 3,
    queued_probe_count: 0,
    running_probe_count: 0,
    settled_credits: "0.00",
    released_credits: "3.00",
    billing_pending: false,
  };
  const cancelled = await print(["visibility", "cancel", "vis_1"], [answer]);
  assert.deepEqual(cancelled.requests, [["POST /v1/visibility/runs/vis_1/cancel"]]);
  assert.equal(cancelled.text, `Run ID            vis_1
Status            cancelled
Cancelled now     3 waiting questions
Settled credits   0.00
Released credits  3.00

Next
  sleepwalker visibility status 'vis_1' --results
`);

  const pending = { ...answer, status: "running", cancelled_now: 1, running_probe_count: 2, released_credits: "0.00", billing_pending: true };
  const { text } = await print(["visibility", "cancel", "vis_1"], [pending]);
  assert.match(text, /^Cancelled now {5}1 waiting question$/m);
  assert.match(text, /^Still running {5}2 questions$/m);
  assert.match(text, /^A question that is already running finishes and uses its credits\. The rest of the reserved credits is released after that\.$/m);

  const ended = { ...answer, status: "completed", already_terminal: true, cancelled_now: 0, settled_credits: "3.00", released_credits: "0.00" };
  const finished = await print(["visibility", "cancel", "vis_1"], [ended]);
  assert.match(finished.text, /^This run had already ended\. Nothing changed\.\n\nRun ID {12}vis_1\nStatus {12}completed\nCancelled now {5}0 waiting questions\n/);
  assert.match(finished.text, /^Released credits {2}0\.00$/m);

  const json = await print(["visibility", "cancel", "vis_1", "--json"], [answer]);
  assert.deepEqual(JSON.parse(json.text), answer);

  const { error, requests } = await run(["visibility", "cancel"], []);
  assert.equal(error?.message, "Usage: sleepwalker visibility cancel <run_id>");
  assert.deepEqual(requests, []);
});

const CONTENT_RESULT = {
  scores: {
    page_type: "homepage",
    sufficiency: { verdict: "partial", score: 55, reasoning: "It names products but no prices." },
    freshness: { score: 0, reasoning: "No dates." },
    overall_score: 61,
    overall_band: "Average",
    overall_score_note: null,
    top_recommendations: [`Add a comparison table.${HOSTILE}\nNext`, "Show test results.", "Say who each jacket is for.", "Add dates."],
  },
};

const PRINTED_SCORE = `Overall    61 - Average
Page type  homepage
Depth      55 - partial
Freshness  0

Top recommendations
- Add a comparison table.[2J]0;title Next
- Show test results.
- Say who each jacket is for.
`;

test("ci status --result and ci run --watch print the scores", async () => {
  const body = { run_id: "ci_1", status: "completed", url: "https://www.example.com", ca_result: CONTENT_RESULT };
  const printed = `Type    Content Intelligence
Run ID  ci_1
Status  completed
URL     https://www.example.com

${PRINTED_SCORE}
Next
  sleepwalker ci status 'ci_1' --result --json
`;
  const status = await print(["ci", "status", "ci_1", "--result"], [body]);
  assert.equal(status.text, printed);
  assert.deepEqual(status.requests, [["GET /v1/content-intelligence/runs/ci_1?include_result=true"]]);

  const watched = await print(["ci", "run", "https://www.example.com", "--watch", "--quiet"], [{ run_id: "ci_1", status: "queued" }, body]);
  assert.equal(watched.text, printed);

  const summary = await print(["ci", "status", "ci_1"], [body]);
  assert.doesNotMatch(summary.text, /Overall/);
  assert.ok(summary.text.endsWith("Next\n  sleepwalker ci status 'ci_1' --result\n"), summary.text);

  const json = await print(["ci", "status", "ci_1", "--result", "--json"], [body]);
  assert.deepEqual(JSON.parse(json.text), body);
});

test("ci trends prints one line per trend with its relevance", async () => {
  const body = {
    trend_discovery: {
      industry: "outdoor equipment retail",
      trends: [
        { topic: "PFAS-free waterproof fabrics", relevance: "high", description: "New rules.", opportunity: "Name the coating." },
        { topic: `Repair services${HOSTILE}\nfor clothing`, relevance: "medium", description: "Repair.", opportunity: "Offer repairs." },
      ],
      billing: { status: "settled", settled_credits: "1.00" },
    },
  };
  const { text, requests } = await print(["ci", "trends", "https://www.example.com", "--language", "de", "--country", "DE"], [body]);
  assert.deepEqual(requests, [
    ["POST /v1/content-intelligence/trends/discover", { url: "https://www.example.com", language: "de", country: "DE" }],
  ]);
  assert.equal(text, `Trends in outdoor equipment retail

high    PFAS-free waterproof fabrics
medium  Repair services[2J]0;title for clothing

Settled credits  1.00
Billing          settled

Next
  sleepwalker ci score 'https://www.example.com'
`);

  const json = await print(["ci", "trends", "https://www.example.com", "--json"], [body]);
  assert.deepEqual(JSON.parse(json.text), body);

  for (const [issue, message] of [
    [{ trend_discovery_issue: true, issue_message: "The page had too little content." }, "The page had too little content."],
    [{ blocked: true, blocked_message: "The page returned HTTP 403." }, "The page returned HTTP 403."],
    [{ site_error: true, site_error_message: "The page returned HTTP 500." }, "The page returned HTTP 500."],
    [{ blocked: true }, "No trends could be found for this page."],
  ]) {
    assert.equal((await print(["ci", "trends", "https://www.example.com"], [{ trend_discovery: issue }])).text, `${message}\n`);
  }

  const { error } = await run(["ci", "trends"], []);
  assert.match(error?.message, /^Usage: sleepwalker ci trends <url>/);
});

// The answers of a saved test do not name their model.
const SAVED_RUN = {
  run_id: "run_4",
  test_id: "test_1",
  status: "completed",
  created_at: "2026-12-22T09:00:00.123456+00:00",
  url: "https://www.example.com/tents",
  explanation: "Mentioned in 2 of 4 answers.",
  ca_result: {
    ...VISIBILITY_RUN.ca_result,
    results: ANSWERS.map(({ model, ...item }) => item),
    platform_results: { perplexity: { model: "sonar" }, openai: { model: "gpt-6-luna" }, grok: { model: "grok-4.3" } },
  },
};

const SAVED_RUN_LIST = {
  test: { id: "test_1", name: `Weekly${HOSTILE}\nbrand check` },
  runs: [
    // A run that waits in the queue says it has a result, but has none.
    { run_id: "run_5", status: "running", created_at: "2026-12-23T09:00:00+00:00", mention_rate: null, delta_mention_rate: null, has_full_result: true },
    { run_id: "run_4", status: "completed", created_at: SAVED_RUN.created_at, mention_rate: 50, delta_mention_rate: 10, total_prompts: 4, has_full_result: true },
    // Every question of run_2 failed, so neither it nor the run after it has a change.
    { run_id: "run_3", status: "completed", created_at: "2026-12-21T09:00:00+00:00", mention_rate: 40, delta_mention_rate: null, total_prompts: 5, has_full_result: true },
    { run_id: "run_2", status: "fail", created_at: "2026-12-20T09:00:00+00:00", mention_rate: null, delta_mention_rate: null, total_prompts: 0, has_full_result: true },
    { run_id: "run_1", status: "completed", created_at: "2026-12-19T09:00:00+00:00", mention_rate: 60, delta_mention_rate: 0, total_prompts: 5, has_full_result: true },
  ],
  has_more: true,
  next_starting_after: "run_1",
};

const PRINTED_SAVED_RUN = `Run ID  run_4
Date    2026-12-22 09:00 UTC
Status  completed
URL     https://www.example.com/tents
`;

test("tests results lists the runs and prints the newest results", async () => {
  const { text, requests } = await print(["tests", "results", "test_1", "--limit", "5"], [SAVED_RUN_LIST, { run: SAVED_RUN }]);
  assert.deepEqual(requests, [["GET /v1/tests/test_1/runs?limit=5"], ["GET /v1/tests/test_1/runs/run_4"]]);
  assert.equal(text, `Runs of Weekly[2J]0;title brand check
  run_5  2026-12-23 09:00 UTC  running
  run_4  2026-12-22 09:00 UTC  completed  mention rate 50%  up 10 points
  run_3  2026-12-21 09:00 UTC  completed  mention rate 40%
  run_2  2026-12-20 09:00 UTC  fail       no answers
  run_1  2026-12-19 09:00 UTC  completed  mention rate 60%  no change

${PRINTED_SAVED_RUN}${PRINTED_ANSWERS}
Next
  sleepwalker tests results 'test_1' --run 'run_4' --answer 1
  sleepwalker tests results 'test_1' --limit 5 --starting-after 'run_1'
`);

  // With --answer the list of runs would only be in the way.
  const answer = await print(["tests", "results", "test_1", "--answer", "2"], [SAVED_RUN_LIST, { run: SAVED_RUN }]);
  assert.deepEqual(answer.requests[0], ["GET /v1/tests/test_1/runs"]);
  assert.equal(answer.text, `${PRINTED_SAVED_RUN}
Answer    2 of 6
Prompt    best[2J]0;title tents?
Platform  openai
Model     gpt-6-luna
Result    not mentioned

  Peak Gear Storm.
`);
});

test("tests results --run prints only that run", async () => {
  const { text, requests } = await print(["tests", "results", "a/b", "--run", "c/../d"], [{ run: SAVED_RUN }]);
  assert.deepEqual(requests, [["GET /v1/tests/a%2Fb/runs/c%2F..%2Fd"]]);
  assert.equal(text, `${PRINTED_SAVED_RUN}${PRINTED_ANSWERS}
Next
  sleepwalker tests results 'a/b' --run 'run_4' --answer 1
`);
});

test("tests results prints the scores of a Content Intelligence test", async () => {
  const run = { ...SAVED_RUN, status: "average", overall_score: 61, overall_band: "Average", ca_result: CONTENT_RESULT };
  const runs = [
    { run_id: "run_4", status: "average", created_at: SAVED_RUN.created_at, overall_score: 61, delta_overall_score: -1, has_full_result: true },
    { run_id: "run_3", status: "denied", created_at: null, overall_score: null, delta_overall_score: null, has_full_result: false },
  ];
  const { text } = await print(["tests", "results", "test_1"], [{ test: { name: "Home page" }, runs, has_more: false }, { run }]);
  assert.equal(text, `Runs of Home page
  run_4  2026-12-22 09:00 UTC  average  score 61  down 1 point
  run_3                        denied

${PRINTED_SAVED_RUN.replace("completed", "average")}
${PRINTED_SCORE}`);
});

test("tests results --json prints the answer of one route", async () => {
  const list = await print(["tests", "results", "test_1", "--json"], [SAVED_RUN_LIST]);
  assert.deepEqual(JSON.parse(list.text), SAVED_RUN_LIST);
  const one = await print(["tests", "results", "test_1", "--run", "run_4", "--json"], [{ test: {}, run: SAVED_RUN }]);
  assert.deepEqual(JSON.parse(one.text), { test: {}, run: SAVED_RUN });
});

test("tests results explains why there is nothing to print", async () => {
  const none = { test: { name: "Home page" }, runs: [], has_more: false, next_starting_after: null };
  for (const [args, body, message] of [
    [[], none, "This saved test has not run yet."],
    [["--starting-after", "run_1"], none, "There are no earlier runs."],
    [[], { ...none, runs: [SAVED_RUN_LIST.runs[0]] }, "None of these runs has results."],
  ]) {
    const { text } = await print(["tests", "results", "test_1", ...args], [body]);
    assert.ok(text.includes(`${message}\n`), text);
  }
  for (const [args, message] of [
    [[], /^Usage: sleepwalker tests results <test_id>/],
    [["test_1", "--run"], /^--run needs a value/],
    [["test_1", "--run", ""], /^--run needs a value/],
    [["test_1", "--limit", "0"], /^--limit takes a whole number from 1/],
    [["test_1", "--starting-after"], /^--starting-after needs a value/],
    [["test_1", "run_4"], /^Unexpected argument: run_4/],
    [["test_1", "--results"], /^Unknown option for tests results: --results/],
  ]) {
    const { error, requests } = await run(["tests", "results", ...args], []);
    assert.match(error?.message, message);
    assert.deepEqual(requests, []);
  }
});

test("tests run prints the results of the run it made", async () => {
  const { text } = await print(["tests", "run", "test_1"], [{ ...SAVED_RUN, test_type: "ai_citations" }]);
  assert.ok(text.endsWith(`
URL     https://www.example.com/tents
${PRINTED_ANSWERS}
Next
  sleepwalker tests results 'test_1' --run 'run_4' --answer 1
  sleepwalker tests results 'test_1'
`), text);
});
