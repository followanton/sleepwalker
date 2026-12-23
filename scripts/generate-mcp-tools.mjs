#!/usr/bin/env node
// Writes mcp/tools.json, the public catalog of the Sleepwalker MCP server tools.
//
//   node scripts/generate-mcp-tools.mjs          write mcp/tools.json
//   node scripts/generate-mcp-tools.mjs --check  fail when mcp/tools.json is out of date
//
// The engine tests compare the tool names below with the tools that
// apps/engine/mcp_server_cloud.py registers, so the two cannot drift apart.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(__dirname, "..");
const outputPath = join(repoRoot, "mcp", "tools.json");

const READ_CREDITS = "Read action. Uses no credits.";

const tools = [
  {
    name: "list_sleepwalker_tests",
    title: "List Sleepwalker tests",
    description: "List saved Content Intelligence and AI Visibility tests for the authenticated account.",
    required_scope: "tests:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_test_results",
    title: "Get Sleepwalker test results",
    description: "Read compact latest run history for a known saved test.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_reports_by_url",
    title: "Get Sleepwalker reports by URL",
    description: "Find recent results for a page address across all saved tests of the account.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_run_result",
    title: "Get Sleepwalker run result",
    description: "Fetch one full structured Content Intelligence or AI Visibility run.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_prompt_response",
    title: "Get Sleepwalker prompt response",
    description: "Fetch one capped AI Visibility prompt response, its citations and the web searches the AI platform reported.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_summaries",
    title: "Get Sleepwalker summaries",
    description: "Read compact run summaries before drilling into full results.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_consistent_recommendations",
    title: "Get Sleepwalker consistent recommendations",
    description: "Find recurring Content Intelligence recommendations across recent runs.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "list_sleepwalker_visibility_runs",
    title: "List Sleepwalker visibility runs",
    description: "List saved AI Visibility runs for the authenticated account.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_visibility_run_status",
    title: "Get Sleepwalker visibility run status",
    description: "Read AI Visibility run status, summary, and results when available.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "list_sleepwalker_visibility_models",
    title: "List Sleepwalker visibility models",
    description: "List the AI models selectable per platform for visibility runs, with credit costs and role keywords. Only platforms with a configured provider key appear.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "list_sleepwalker_content_runs",
    title: "List Sleepwalker Content Intelligence runs",
    description: "List saved Content Intelligence runs for the authenticated account.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "get_sleepwalker_content_run_status",
    title: "Get Sleepwalker Content Intelligence run status",
    description: "Read Content Intelligence run status and result when available.",
    required_scope: "runs:read",
    category: "read",
    read_only: true,
    billable: false,
    creates_run: false,
    credit_behavior: READ_CREDITS,
  },
  {
    name: "create_sleepwalker_test",
    title: "Create Sleepwalker test",
    description: "Save a Content Intelligence or AI Visibility test, which can run by itself every day or every week.",
    required_scope: "tests:write",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Saving uses no credits. Every scheduled run uses as many as a run you start yourself.",
  },
  {
    name: "update_sleepwalker_test",
    title: "Update Sleepwalker test",
    description: "Change a saved test, or turn its schedule on or off. Only the fields you send change.",
    required_scope: "tests:write",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Saving uses no credits. Every scheduled run uses as many as a run you start yourself.",
  },
  {
    name: "delete_sleepwalker_test",
    title: "Delete Sleepwalker test",
    description: "Delete a saved test together with all its runs and results. This cannot be undone.",
    required_scope: "tests:write",
    category: "action",
    read_only: false,
    billable: false,
    creates_run: false,
    credit_behavior: "Uses no credits.",
  },
  {
    name: "serialize_sleepwalker_page_content",
    title: "Serialize Sleepwalker page content",
    description: "Extract one URL into normalized page content for agents and workflows.",
    required_scope: "pages:content:serialize",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Uses credits when page content is returned.",
  },
  {
    name: "suggest_sleepwalker_visibility_prompts",
    title: "Suggest Sleepwalker visibility prompts",
    description: "Generate AI Visibility prompt ideas for a URL and target entity.",
    required_scope: "visibility:prompts:suggest",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Uses credits when suggestions are returned.",
  },
  {
    name: "create_sleepwalker_visibility_run",
    title: "Create Sleepwalker visibility run",
    description: "Queue a saved AI Visibility run from prompts and platforms or explicit probes.",
    required_scope: "visibility:runs:create",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: true,
    credit_behavior: "Uses credits for each queued probe.",
  },
  {
    name: "cancel_sleepwalker_visibility_run",
    title: "Cancel Sleepwalker visibility run",
    description: "Cancel the queued remainder of an AI Visibility run. Probes no worker has picked up never run; probes already executing finish and settle normally.",
    required_scope: "visibility:runs:create",
    category: "action",
    read_only: false,
    billable: false,
    creates_run: false,
    credit_behavior: "Uses no credits. Releases the reserved credits of probes that did not run.",
  },
  {
    name: "discover_sleepwalker_content_trends",
    title: "Discover Sleepwalker content trends",
    description: "Find relevant content and market trends for one URL.",
    required_scope: "content_intelligence:trends:discover",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Uses credits when trends are returned.",
  },
  {
    name: "score_sleepwalker_content",
    title: "Score Sleepwalker content",
    description: "Score a page and return prioritized Content Intelligence recommendations.",
    required_scope: "content_intelligence:content:score",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: false,
    credit_behavior: "Uses credits when scoring completes.",
  },
  {
    name: "create_sleepwalker_content_run",
    title: "Create Sleepwalker Content Intelligence run",
    description: "Queue a saved Content Intelligence run for one URL.",
    required_scope: "content_intelligence:runs:create",
    category: "action",
    read_only: false,
    billable: true,
    creates_run: true,
    credit_behavior: "Uses credits based on analysis depth.",
  },
];

const catalog = {
  generated_from: "scripts/generate-mcp-tools.mjs",
  server: "Self-hosted Sleepwalker MCP server (apps/engine/mcp_server_cloud.py)",
  default_endpoint: "http://localhost:8002/mcp",
  authentication: ["OAuth", "Bearer token"],
  credits: "Credits are the usage meter of your own Sleepwalker instance.",
  tools,
};

const serialized = `${JSON.stringify(catalog, null, 2)}\n`;

if (process.argv.includes("--check")) {
  const existing = readFileSync(outputPath, "utf8");
  if (existing !== serialized) {
    console.error("mcp/tools.json is out of date. Run: node scripts/generate-mcp-tools.mjs");
    process.exit(1);
  }
  console.log("mcp/tools.json is up to date.");
} else {
  writeFileSync(outputPath, serialized);
  console.log(`Wrote mcp/tools.json with ${tools.length} tools.`);
}
