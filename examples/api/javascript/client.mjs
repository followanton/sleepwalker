// A tiny, dependency-free Sleepwalker client for Node 18+.
// Copy it into your project, or run the example at the bottom against your
// own instance:
//   export SLEEPWALKER_API_BASE_URL=http://localhost:8000
//   export SLEEPWALKER_API_KEY=sw_api_live_...
//   node client.mjs
//
// It handles auth, errors, run polling, and cursor pagination so your
// own code does not have to.

import { realpathSync } from "node:fs";
import { pathToFileURL } from "node:url";

const TERMINAL = new Set(["completed", "partially_completed", "failed", "cancelled"]);

export class SleepwalkerError extends Error {
  constructor(message, { status, payload } = {}) {
    super(message);
    this.name = "SleepwalkerError";
    this.status = status;
    this.payload = payload;
  }
}

// Turn the body of a failed request into one line of text.
function errorMessage(status, payload) {
  const detail = payload?.detail ?? payload;
  if (typeof detail === "string") return detail;
  // 422: one entry per wrong field
  if (Array.isArray(detail)) return detail.map((e) => `${e.loc.join(".")}: ${e.msg}`).join("; ");
  return detail?.message || detail?.error || detail?.reason || `HTTP ${status}`;
}

function parseJson(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null; // not JSON, for example the error page of a proxy
  }
}

export class SleepwalkerClient {
  constructor({
    apiKey = process.env.SLEEPWALKER_API_KEY,
    baseUrl = process.env.SLEEPWALKER_API_BASE_URL || "http://localhost:8000",
  } = {}) {
    if (!apiKey) throw new Error("Set SLEEPWALKER_API_KEY or pass { apiKey }.");
    this.apiKey = apiKey;
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  async request(method, path, { query, body } = {}) {
    const url = new URL(path, `${this.baseUrl}/`);
    for (const [k, v] of Object.entries(query || {})) {
      if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
    }
    const res = await fetch(url, {
      method,
      headers: {
        Authorization: `Bearer ${this.apiKey}`,
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = parseJson(await res.text());
    if (!res.ok) {
      throw new SleepwalkerError(errorMessage(res.status, payload), { status: res.status, payload });
    }
    return payload;
  }

  // Actions
  serializePage(url, opts = {}) {
    return this.request("POST", "/v1/pages/content/serialize", { body: { url, ...opts } });
  }
  createVisibilityRun(body) {
    return this.request("POST", "/v1/visibility/runs", { body });
  }
  getVisibilityRun(runId, query = {}) {
    return this.request("GET", `/v1/visibility/runs/${runId}`, { query });
  }
  scoreContent(url, opts = {}) {
    return this.request("POST", "/v1/content-intelligence/content/score", { body: { url, ...opts } });
  }

  // Saved tests
  async createTest(body) {
    return (await this.request("POST", "/v1/tests", { body })).test;
  }
  async updateTest(testId, changes) {
    return (await this.request("PATCH", `/v1/tests/${testId}`, { body: changes })).test;
  }
  runTest(testId) {
    return this.request("POST", `/v1/tests/${testId}/run`);
  }
  async getTestRun(testId, runId) {
    return (await this.request("GET", `/v1/tests/${testId}/runs/${runId}`)).run;
  }

  // Reads
  usage(query = {}) {
    return this.request("GET", "/v1/usage", { query });
  }

  // Poll a run until it reaches a terminal status.
  async waitForRun(runId, { intervalMs = 5000, timeoutMs = 900000, query = {} } = {}) {
    const started = Date.now();
    for (;;) {
      const run = await this.getVisibilityRun(runId, query);
      if (TERMINAL.has(String(run.status || "").toLowerCase())) return run;
      if (Date.now() - started > timeoutMs) {
        throw new SleepwalkerError(`Run ${runId} still ${run.status} after ${timeoutMs}ms`, { payload: run });
      }
      await new Promise((r) => setTimeout(r, intervalMs));
    }
  }

  // Walk every page of a list: /v1/tests, /v1/tests/{test_id}/runs,
  // /v1/visibility/runs and /v1/content-intelligence/runs.
  async *paginate(path, { query = {}, pageSize = 50 } = {}) {
    let after;
    for (;;) {
      const page = await this.request("GET", path, { query: { ...query, limit: pageSize, starting_after: after } });
      const items = page.runs || page.items || page.tests || [];
      for (const item of items) yield item;
      if (!page.has_more) return;
      after = page.next_starting_after;
    }
  }
}

// True when Node was started with this file (node client.mjs), not when
// another file imports it. Comparing file URLs works for paths with spaces,
// and the real path covers a path that goes through a symlink.
function isMainModule() {
  const script = process.argv[1];
  if (!script) return false;
  try {
    return [script, realpathSync(script)].some((path) => pathToFileURL(path).href === import.meta.url);
  } catch {
    return false;
  }
}

// Example
if (isMainModule()) {
  const sw = new SleepwalkerClient();
  const run = await sw.createVisibilityRun({
    url: "https://www.example.com",
    target_entity: "Acme Outdoor",
    prompts: ["What are the best waterproof hiking jackets?"],
    platforms: ["perplexity"],
  });
  console.log("queued:", run.run_id);
  const done = await sw.waitForRun(run.run_id, { query: { include_results: true } });
  console.log("status:", done.status);
}
