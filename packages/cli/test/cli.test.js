import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
import test from "node:test";
import { runCli } from "../src/cli.js";
import {
  ADD_CREDITS_COMMAND,
  CREATE_KEY_COMMAND,
  DEFAULT_API_BASE_URL,
  isLoopbackHost,
  validateApiBaseUrl,
} from "../src/config.js";

function memoryIo({ env = {}, responses = [] } = {}) {
  const isolatedEnv = {
    SLEEPWALKER_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-test-")),
    ...env,
  };
  let responseIndex = 0;
  const stdoutChunks = [];
  const stderrChunks = [];
  const requests = [];
  const sleeps = [];
  return {
    io: {
      env: isolatedEnv,
      stdout: { write: (chunk) => stdoutChunks.push(String(chunk)) },
      stderr: { write: (chunk) => stderrChunks.push(String(chunk)) },
      sleep: async (ms) => {
        sleeps.push(ms);
      },
      fetch: async (url, options = {}) => {
        requests.push({ url: String(url), options });
        const next = responses[responseIndex] || { status: 200, body: {} };
        responseIndex += 1;
        if (next.error) {
          const error = new Error(next.error.message || "network error", { cause: next.error.cause });
          error.name = next.error.name || "Error";
          throw error;
        }
        const text = typeof next.body === "string" ? next.body : JSON.stringify(next.body);
        return {
          ok: next.status >= 200 && next.status < 300,
          status: next.status,
          url: next.url || String(url),
          // Map matches the Headers surface the CLI relies on (get, entries);
          // scripted entries use lowercase names, like real Headers.
          headers: new Map(Object.entries(next.headers || {})),
          text: async () => text,
          body: new Blob([text ?? ""]).stream(),
        };
      },
      // Every host name leads to a public address, and no test asks a real
      // name server.
      lookup: async () => [{ address: "203.0.113.10", family: 4 }],
    },
    stdout: () => stdoutChunks.join(""),
    stderr: () => stderrChunks.join(""),
    requests,
    sleeps,
  };
}

function interactiveIo({ env = {}, responses = [], idempotencyKeyFactory } = {}) {
  const isolatedEnv = {
    SLEEPWALKER_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-test-")),
    ...env,
  };
  let responseIndex = 0;
  const stdin = new PassThrough();
  const stdoutStream = new PassThrough();
  stdin.isTTY = true;
  stdin.setRawMode = () => {};
  const stdoutChunks = [];
  const requests = [];
  stdoutStream.isTTY = true;
  stdoutStream.on("data", (chunk) => stdoutChunks.push(String(chunk)));
  return {
    stdin,
    io: {
      env: isolatedEnv,
      stdin,
      stdout: stdoutStream,
      stderr: { write: () => {} },
      idempotencyKeyFactory,
      fetch: async (url, options = {}) => {
        requests.push({ url: String(url), options });
        const next = responses[responseIndex] || { status: 200, body: {} };
        responseIndex += 1;
        return {
          ok: next.status >= 200 && next.status < 300,
          status: next.status,
          text: async () => JSON.stringify(next.body),
        };
      },
      sleep: async () => {},
    },
    stdout: () => stdoutChunks.join(""),
    requests,
  };
}

// Types an answer as soon as the question is on the screen, or was printed
// this many times.
async function answer(session, question, text, times = 1) {
  for (let tries = 0; session.stdout().split(question).length <= times; tries += 1) {
    assert.ok(tries < 1000, `it never asked: ${question}`);
    await new Promise((resolve) => setTimeout(resolve, 2));
  }
  session.stdin.write(text);
}

test("prints help", async () => {
  const { io, stdout } = memoryIo();
  await runCli(["--help"], io);
  assert.match(stdout(), /Sleepwalker CLI/);
  assert.match(stdout(), /Start here/);
  assert.match(stdout(), /sleepwalker init/);
  assert.match(stdout(), /sleepwalker commands/);
  assert.doesNotMatch(stdout(), /sleepwalker visibility run <url>/);
});

test("prints full command reference separately", async () => {
  const { io, stdout } = memoryIo();
  await runCli(["commands"], io);
  assert.match(stdout(), /command reference/);
  assert.match(stdout(), /sleepwalker menu/);
  assert.match(stdout(), /sleepwalker visibility run <url>/);
  assert.match(stdout(), /sleepwalker ci run <url>/);
});

test("interactive menu requires a TTY", async () => {
  const { io } = memoryIo();
  await assert.rejects(
    () => runCli(["menu"], io),
    /Interactive menu requires a terminal/,
  );
});

test("prints version without falling through to help", async () => {
  const { io, stdout } = memoryIo();
  await runCli(["--version"], io);
  const pkg = JSON.parse(fs.readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  assert.equal(stdout(), `${pkg.version}\n`);
});

test("init guides setup before API key is configured", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  const { io, stdout, requests } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["init"], io);
  assert.equal(requests.length, 0);
  assert.match(stdout(), /Sleepwalker CLI setup/);
  assert.match(stdout(), /API key\s+not configured/);
  assert.ok(stdout().includes(CREATE_KEY_COMMAND));
  assert.match(stdout(), /sleepwalker login asks for the key and stores it/);
});

test("login asks for the key without showing it, stores it and checks the connection", async () => {
  const session = interactiveIo({
    responses: [{ status: 200, body: { credits: { available_credit_units: "42.00" } } }],
  });
  const run = runCli(["login"], session.io);
  await answer(session, "it is not shown", "sw_api_live_abcdefghijklmnopqrstuvwxyz\r");
  await run;
  assert.ok(session.stdout().includes(CREATE_KEY_COMMAND));
  assert.doesNotMatch(session.stdout(), /abcdefghijklm/);
  assert.match(session.stdout(), /Sleepwalker CLI is ready/);
  assert.equal(session.requests[0].options.headers.Authorization, "Bearer sw_api_live_abcdefghijklmnopqrstuvwxyz");
  const stored = JSON.parse(fs.readFileSync(path.join(session.io.env.SLEEPWALKER_CONFIG_DIR, "config.json"), "utf8"));
  assert.equal(stored.apiKey, "sw_api_live_abcdefghijklmnopqrstuvwxyz");
});

test("login stores nothing when it is left with Ctrl+C", async () => {
  const session = interactiveIo();
  const run = runCli(["auth", "login"], session.io);
  await Promise.all([
    assert.rejects(run, /No API key was entered/),
    answer(session, "it is not shown", "sw_api_live_half\u0003"),
  ]);
  assert.deepEqual(fs.readdirSync(session.io.env.SLEEPWALKER_CONFIG_DIR), []);
  assert.equal(session.requests.length, 0);
});

test("login says what to do when it cannot ask", async () => {
  const { io, stdout, requests } = memoryIo();
  await runCli(["login"], io);
  assert.ok(stdout().includes(CREATE_KEY_COMMAND));
  assert.match(stdout(), /run this in a terminal, where it can ask for the key:\n\n {2}sleepwalker login\n/);
  assert.match(stdout(), /In a script, set SLEEPWALKER_API_KEY instead\./);
  assert.equal(requests.length, 0);
});

test("without an API key a command says how to make one and store it", async () => {
  for (const args of [["doctor"], ["credits"], ["tests", "run", "test_123", "--json"], ["auth", "key", "show"]]) {
    const { io, stdout, requests } = memoryIo();
    const error = await runCli(args, io).then(() => null, (reason) => reason);
    const text = `${stdout()}${error?.message}`;
    assert.ok(text.includes(CREATE_KEY_COMMAND), text);
    assert.match(text, /`sleepwalker login`/);
    // That command would leave the key in the history of the shell.
    assert.doesNotMatch(text, /auth key set/);
    assert.equal(requests.length, 0);
  }
});

test("no text sends people to a web console or a sign-up page", async () => {
  for (const args of [["--help"], ["commands"], ["init"], ["login"]]) {
    const { io, stdout } = memoryIo();
    await runCli(args, io);
    assert.doesNotMatch(stdout(), /console|dashboard|web app|sign up|create an account|localhost:3000/i, args.join(" "));
  }
});

test("init detects stored API key without calling API", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "config.json"), JSON.stringify({ apiKey: "test_api_key_not_real" }));
  const { io, stdout, requests } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["init"], io);
  assert.equal(requests.length, 0);
  assert.match(stdout(), /API key\s+configured/);
  assert.match(stdout(), /sleepwalker doctor/);
});

test("supports forced color and NO_COLOR", async () => {
  const colored = memoryIo({ env: { FORCE_COLOR: "1" } });
  await runCli(["--help"], colored.io);
  assert.match(colored.stdout(), /\u001b\[/);

  const plain = memoryIo({ env: { FORCE_COLOR: "1", NO_COLOR: "1" } });
  await runCli(["--help"], plain.io);
  assert.doesNotMatch(plain.stdout(), /\u001b\[/);
});

test("stores and masks API key", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  const { io, stdout } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["auth", "key", "set", "test_api_key_not_real_abcdefghijklmnopqrstuvwxyz"], io);
  assert.match(stdout(), /Stored API key test_api_key/);
  const stored = JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8"));
  assert.equal(stored.apiKey, "test_api_key_not_real_abcdefghijklmnopqrstuvwxyz");
  assert.equal(fs.statSync(path.join(dir, "config.json")).mode & 0o777, 0o600);
});

test("stores API base URL override", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  const { io, stdout } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["config", "set", "api-base-url", "https://api.example.com/"], io);
  assert.match(stdout(), /https:\/\/api\.example\.com/);
  const stored = JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8"));
  assert.equal(stored.apiBaseUrl, "https://api.example.com");

  const shown = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["config", "show"], shown.io);
  assert.match(shown.stdout(), /https:\/\/api\.example\.com/);
});

test("allows HTTP API base URL only for loopback hosts", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  const local = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["config", "set", "api-base-url", "http://127.0.0.1:8010/"], local.io);
  const stored = JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8"));
  assert.equal(stored.apiBaseUrl, "http://127.0.0.1:8010");

  const remote = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-")) } });
  await assert.rejects(
    () => runCli(["config", "set", "api-base-url", "http://api.example.com"], remote.io),
    /HTTP API base URLs are only allowed for localhost/,
  );

  const fakeLoopback = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-")) } });
  await assert.rejects(
    () => runCli(["config", "set", "api-base-url", "http://127.example.com"], fakeLoopback.io),
    /HTTP API base URLs are only allowed for localhost/,
  );
});

test("calls usage endpoint for credits", async () => {
  const { io, stdout, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        credits: {
          available_credit_units: "42.00",
          used_credit_units: "3.00",
          active_grant_count: 1,
        },
      },
    }],
  });
  await runCli(["credits"], io);
  assert.equal(new URL(requests[0].url).pathname, "/v1/usage");
  assert.equal(requests[0].options.headers.Authorization, "Bearer sw_api_live_test");
  assert.match(stdout(), /Available credits\s+42\.00/);
});

test("activity list names the run and the page, and says when nothing has run", async () => {
  const env = { SLEEPWALKER_API_KEY: "sw_api_live_test" };
  const run = {
    kind: "saved_test_run",
    source: "saved_test",
    status: "completed",
    created_at: "2026-12-23T09:00:00+00:00",
    run_id: "run_1",
    url: "https://www.example.com/\u001b[2J",
  };
  const list = memoryIo({ env, responses: [{ status: 200, body: { items: [run] } }] });
  await runCli(["activity", "list"], list.io);
  assert.equal(list.stdout(), "2026-12-23T09:00:00+00:00  saved_test  saved_test_run  completed  run_1  https://www.example.com/[2J\n");

  for (const [options, text] of [[[], "No runs yet.\n"], [["--kind", "content_run"], "No runs of this kind yet.\n"]]) {
    const empty = memoryIo({ env, responses: [{ status: 200, body: { items: [] } }] });
    await runCli(["activity", "list", ...options], empty.io);
    assert.equal(empty.stdout(), text);
  }
});

test("doctor checks API key and usage endpoint", async () => {
  const { io, stdout, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        credits: {
          available_credit_units: "42.00",
          used_credit_units: "3.00",
        },
      },
    }],
  });
  await runCli(["doctor"], io);
  assert.equal(new URL(requests[0].url).pathname, "/v1/usage");
  assert.match(stdout(), /Sleepwalker CLI is ready/);
  assert.match(stdout(), /Available credits\s+42\.00/);
  assert.match(stdout(), /Next/);
  assert.match(stdout(), /sleepwalker reports by-url https:\/\/www\.example\.com/);
  assert.ok(stdout().includes(CREATE_KEY_COMMAND));
});

test("auth whoami prints the account and its credits", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body: { user_id: "user-1\u001b[2J", credits: { available_credit_units: "12.50", used_credit_units: "3.00" } } }],
  });
  await runCli(["auth", "whoami"], io);
  assert.match(stdout(), /^Account\s+user-1\[2J\nAvailable credits\s+12\.50\nUsed credits\s+3\.00\n/);
});

test("an error text from the engine cannot control the terminal", async () => {
  const env = { SLEEPWALKER_API_KEY: "sw_api_live_test" };
  const responses = [{ status: 403, body: { detail: "No access\u001b]0;title\u0007" } }];
  const doctor = memoryIo({ env, responses });
  await assert.rejects(() => runCli(["doctor"], doctor.io), /found setup issues/);
  assert.match(doctor.stdout(), /API reachability: 403 No access\]0;title\n/);

  const menu = interactiveIo({ env, responses });
  const run = runCli(["menu"], menu.io);
  await answer(menu, "Show credits", "\x1B[B\r");
  await answer(menu, "Press Enter to return to the menu.", "\n");
  // The menu is drawn again when the arrow moves and when it comes back.
  await answer(menu, "Show credits", "q", 3);
  await run;
  assert.match(menu.stdout(), / No access\]0;title\n/);
});

// --- API base URL: local default and one validation rule for every source ---

// Every command that sends a request to the engine. `--watch` is included so
// the polling path is covered too.
const ENGINE_COMMANDS = [
  ["credits"],
  ["usage"],
  ["auth", "whoami"],
  ["activity", "list"],
  ["tests", "list"],
  ["tests", "show", "test_123"],
  ["tests", "create", "--type", "content_intelligence", "--name", "Home", "--url", "https://www.example.com"],
  ["tests", "update", "test_123", "--schedule", "weekly"],
  ["tests", "delete", "test_123", "--yes"],
  ["tests", "run", "test_123"],
  ["tests", "results", "test_123"],
  ["reports", "by-url", "https://www.example.com"],
  ["page", "serialize", "https://www.example.com"],
  ["visibility", "suggest-prompts", "https://www.example.com", "--brand", "Acme Outdoor"],
  ["visibility", "models"],
  [
    "visibility", "run", "https://www.example.com",
    "--brand", "Acme Outdoor",
    "--prompt", "What are the best waterproof hiking jackets?",
    "--platform", "perplexity",
    "--watch",
  ],
  ["visibility", "status", "run_123"],
  ["visibility", "cancel", "run_123"],
  ["visibility", "list"],
  ["ci", "trends", "https://www.example.com"],
  ["ci", "score", "https://www.example.com"],
  ["ci", "run", "https://www.example.com", "--watch"],
  ["ci", "status", "run_123"],
  ["ci", "list"],
];

const HTTP_RULE = /HTTP API base URLs are only allowed for localhost or loopback addresses/;

function configDirWith(config) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  fs.writeFileSync(path.join(dir, "config.json"), JSON.stringify(config));
  return dir;
}

test("uses the local engine when no API base URL is configured", async () => {
  const { io, requests } = memoryIo({ env: { SLEEPWALKER_API_KEY: "sw_api_live_test" } });
  await runCli(["credits"], io);
  assert.equal(requests.length, 1);
  assert.equal(new URL(requests[0].url).origin, "http://localhost:8000");
  assert.equal(new URL(requests[0].url).pathname, "/v1/usage");

  const shown = memoryIo();
  await runCli(["config", "show", "--json"], shown.io);
  const payload = JSON.parse(shown.stdout());
  assert.equal(payload.api_base_url, DEFAULT_API_BASE_URL);
  assert.equal(payload.api_base_url, "http://localhost:8000");
  assert.equal(payload.api_base_url_source, "default");
});

test("help, command reference and init name the local defaults", async () => {
  const help = memoryIo();
  await runCli(["--help"], help.io);
  assert.match(help.stdout(), /API base\n\s+http:\/\/localhost:8000\n/);

  const commands = memoryIo();
  await runCli(["commands"], commands.io);
  assert.match(commands.stdout(), /SLEEPWALKER_API_BASE_URL\s+Address of your engine\. Defaults to http:\/\/localhost:8000\./);
  assert.match(commands.stdout(), /Plain http:\/\/ works only for localhost and loopback addresses\./);

  const init = memoryIo();
  await runCli(["init"], init.io);
  assert.match(init.stdout(), /API base\s+http:\/\/localhost:8000/);
  assert.match(init.stdout(), /sleepwalker reports by-url https:\/\/www\.example\.com/);
  assert.equal(init.requests.length, 0);
});

test("refuses a remote http API base URL from the environment on every engine command", async () => {
  for (const args of ENGINE_COMMANDS) {
    const { io, requests } = memoryIo({
      env: {
        SLEEPWALKER_API_KEY: "sw_api_live_test",
        SLEEPWALKER_API_BASE_URL: "http://remote-host:8000",
      },
      responses: [{ status: 200, body: { run_id: "run_123", status: "completed" } }],
    });
    await assert.rejects(
      () => runCli(args, io),
      (error) => {
        assert.match(error.message, /^SLEEPWALKER_API_BASE_URL was refused\./, args.join(" "));
        assert.match(error.message, HTTP_RULE, args.join(" "));
        return true;
      },
    );
    assert.equal(requests.length, 0, `${args.join(" ")} must not send a request`);
  }
});

test("refuses every API base URL from the environment that is not https or loopback http", async () => {
  const refused = [
    ["http://remote-host", HTTP_RULE],
    ["http://192.168.1.20:8000", HTTP_RULE],
    ["http://0.0.0.0:8000", HTTP_RULE],
    ["http://localhost.example.com:8000", HTTP_RULE],
    ["http://127.0.0.1.example.com:8000", HTTP_RULE],
    // The host is what follows the "@", not the part that looks local.
    ["http://localhost@remote-host:8000", HTTP_RULE],
    ["http://127.0.0.1:8000@remote-host", HTTP_RULE],
    ["HTTP://Remote-Host:8000", HTTP_RULE],
    ["ftp://localhost:8000", /API base URL must start with https:\/\/ or http:\/\//],
    ["file:///tmp/engine", /API base URL must start with https:\/\/ or http:\/\//],
    ["localhost:8000", /API base URL must start with https:\/\/ or http:\/\//],
    ["//remote-host:8000", /Invalid API base URL/],
    ["remote-host", /Invalid API base URL/],
    ["   ", /Invalid API base URL/],
  ];
  for (const [value, expected] of refused) {
    const { io, requests } = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test", SLEEPWALKER_API_BASE_URL: value },
    });
    await assert.rejects(
      () => runCli(["credits"], io),
      (error) => {
        assert.match(error.message, /^SLEEPWALKER_API_BASE_URL was refused\./, value);
        assert.match(error.message, expected, value);
        return true;
      },
    );
    assert.equal(requests.length, 0, `${value} must not send a request`);
  }
});

test("accepts loopback http and remote https API base URLs from the environment", async () => {
  const accepted = [
    ["http://127.0.0.1:8000", "http://127.0.0.1:8000"],
    ["http://localhost:8000", "http://localhost:8000"],
    ["http://localhost:8000/", "http://localhost:8000"],
    ["http://LOCALHOST:8010", "http://localhost:8010"],
    ["http://127.0.0.2:9000", "http://127.0.0.2:9000"],
    ["http://[::1]:8000", "http://[::1]:8000"],
    ["https://engine.example.com", "https://engine.example.com"],
    ["https://engine.example.com:8443/", "https://engine.example.com:8443"],
  ];
  for (const [value, origin] of accepted) {
    const { io, requests } = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test", SLEEPWALKER_API_BASE_URL: value },
    });
    await runCli(["credits"], io);
    assert.equal(requests.length, 1, value);
    assert.equal(new URL(requests[0].url).origin, origin, value);
    assert.equal(new URL(requests[0].url).pathname, "/v1/usage", value);
    assert.equal(requests[0].options.headers.Authorization, "Bearer sw_api_live_test", value);

    const shown = memoryIo({ env: { SLEEPWALKER_API_BASE_URL: value } });
    await runCli(["config", "show", "--json"], shown.io);
    const payload = JSON.parse(shown.stdout());
    assert.equal(payload.api_base_url, origin, value);
    assert.equal(payload.api_base_url_source, "env", value);
  }
});

test("refuses an invalid stored API base URL before any request", async () => {
  const invalid = [
    ["http://remote-host:8000", HTTP_RULE],
    ["ftp://engine.example.com", /API base URL must start with https:\/\/ or http:\/\//],
    ["not a url", /Invalid API base URL/],
    [8000, /Invalid API base URL/],
    [{ url: "https://engine.example.com" }, /Invalid API base URL/],
  ];
  for (const [apiBaseUrl, expected] of invalid) {
    const dir = configDirWith({ apiKey: "sw_api_live_test", apiBaseUrl });
    const label = JSON.stringify(apiBaseUrl);
    for (const args of [["credits"], ["ci", "run", "https://www.example.com"], ["config", "show"]]) {
      const { io, requests } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
      await assert.rejects(
        () => runCli(args, io),
        (error) => {
          assert.match(error.message, /^The stored API base URL in .*config\.json was refused\./, label);
          assert.match(error.message, expected, label);
          assert.match(error.message, /sleepwalker config clear api-base-url/, label);
          return true;
        },
      );
      assert.equal(requests.length, 0, `${label}: ${args.join(" ")} must not send a request`);
    }
  }
});

test("a stored API base URL that was refused can be replaced or cleared", async () => {
  const replaceDir = configDirWith({ apiKey: "sw_api_live_test", apiBaseUrl: "http://remote-host:8000" });
  await runCli(
    ["config", "set", "api-base-url", "https://engine.example.com"],
    memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: replaceDir } }).io,
  );
  const replaced = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: replaceDir } });
  await runCli(["credits"], replaced.io);
  assert.equal(new URL(replaced.requests[0].url).origin, "https://engine.example.com");

  const clearDir = configDirWith({ apiKey: "sw_api_live_test", apiBaseUrl: "http://remote-host:8000" });
  await runCli(["config", "clear", "api-base-url"], memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: clearDir } }).io);
  const cleared = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: clearDir } });
  await runCli(["credits"], cleared.io);
  assert.equal(new URL(cleared.requests[0].url).origin, "http://localhost:8000");
});

test("a refused environment value never falls back to the stored value or the default", async () => {
  const dir = configDirWith({ apiKey: "sw_api_live_test", apiBaseUrl: "https://engine.example.com" });
  const refused = memoryIo({
    env: { SLEEPWALKER_CONFIG_DIR: dir, SLEEPWALKER_API_BASE_URL: "http://remote-host:8000" },
  });
  await assert.rejects(() => runCli(["credits"], refused.io), HTTP_RULE);
  assert.equal(refused.requests.length, 0);

  // A valid environment value still wins over the stored one.
  const env = memoryIo({
    env: { SLEEPWALKER_CONFIG_DIR: dir, SLEEPWALKER_API_BASE_URL: "http://127.0.0.1:8000" },
  });
  await runCli(["credits"], env.io);
  assert.equal(new URL(env.requests[0].url).origin, "http://127.0.0.1:8000");
});

test("a refused API base URL is never repeated in the error", async () => {
  const { io, requests } = memoryIo({
    env: {
      SLEEPWALKER_API_KEY: "sw_api_live_test",
      // A secret pasted into the wrong variable must not end up in logs.
      SLEEPWALKER_API_BASE_URL: "sw_api_live_pasted_into_the_wrong_variable",
    },
  });
  await assert.rejects(
    () => runCli(["credits"], io),
    (error) => {
      assert.match(error.message, /Invalid API base URL/);
      assert.doesNotMatch(error.message, /pasted_into_the_wrong_variable/);
      return true;
    },
  );
  assert.equal(requests.length, 0);
});

test("doctor reports a refused API base URL as a failed check and sends nothing", async () => {
  const env = {
    SLEEPWALKER_API_KEY: "sw_api_live_test",
    SLEEPWALKER_API_BASE_URL: "http://remote-host:8000",
  };
  const human = memoryIo({ env });
  await assert.rejects(() => runCli(["doctor"], human.io), /doctor found setup issues/);
  assert.equal(human.requests.length, 0);
  assert.match(human.stdout(), /Sleepwalker CLI needs attention/);
  assert.match(human.stdout(), /error\s+API base: SLEEPWALKER_API_BASE_URL was refused\./);
  assert.match(human.stdout(), HTTP_RULE);

  const json = memoryIo({ env });
  await assert.rejects(() => runCli(["doctor", "--json"], json.io), /doctor found setup issues/);
  assert.equal(json.requests.length, 0);
  const payload = JSON.parse(json.stdout());
  assert.equal(payload.ready, false);
  assert.equal(payload.api_base_url, null);
  assert.equal(payload.api_base_url_source, "env");
  assert.equal(payload.checks[0].name, "API base");
  assert.equal(payload.checks[0].status, "error");
  assert.match(payload.checks[0].detail, HTTP_RULE);
  assert.equal(payload.checks.some((check) => check.name === "API reachability"), false);
});

test("help and init explain a refused API base URL instead of failing", async () => {
  const env = {
    SLEEPWALKER_API_KEY: "sw_api_live_test",
    SLEEPWALKER_API_BASE_URL: "http://remote-host:8000",
  };
  const help = memoryIo({ env });
  await runCli(["--help"], help.io);
  assert.match(help.stdout(), /Config needs attention: SLEEPWALKER_API_BASE_URL was refused\./);
  assert.match(help.stdout(), /API base\n\s+Not available until the config issue above is fixed\./);
  assert.doesNotMatch(help.stdout(), /localhost:8000|remote-host/);

  const init = memoryIo({ env });
  await runCli(["init", "--json"], init.io);
  const payload = JSON.parse(init.stdout());
  assert.equal(payload.configured, false);
  assert.equal(payload.api_base_url, null);
  assert.match(payload.config_error, HTTP_RULE);

  const initHuman = memoryIo({ env });
  await runCli(["init"], initHuman.io);
  assert.match(initHuman.stdout(), /Config issue\nSLEEPWALKER_API_BASE_URL was refused\./);
  // No "API base" row: no address is in use while the configured one is refused.
  assert.doesNotMatch(initHuman.stdout(), /^API base\s/m);

  assert.equal(help.requests.length + init.requests.length + initHuman.requests.length, 0);
});

test("help and init report an unreadable config file and show no address", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-"));
  fs.writeFileSync(path.join(dir, "config.json"), "{ not json");
  const help = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["--help"], help.io);
  assert.match(help.stdout(), /Config needs attention: Could not read Sleepwalker config at /);
  assert.match(help.stdout(), /API base\n\s+Not available until the config issue above is fixed\./);

  const init = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["init", "--json"], init.io);
  const payload = JSON.parse(init.stdout());
  assert.equal(payload.configured, false);
  assert.equal(payload.api_base_url, null);
  assert.match(payload.config_error, /Could not read Sleepwalker config at /);

  const credits = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir, SLEEPWALKER_API_KEY: "sw_api_live_test" } });
  await assert.rejects(() => runCli(["credits"], credits.io), /Could not read Sleepwalker config at /);
  assert.equal(help.requests.length + init.requests.length + credits.requests.length, 0);
});

test("okf export needs no engine and ignores a refused API base URL", async () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-okf-test-"));
  const { io, stdout, requests } = memoryIo({
    env: { SLEEPWALKER_API_BASE_URL: "http://remote-host:8000" },
    responses: [{
      status: 200,
      body: "<html><head><title>Start</title></head><body><main><h1>Start</h1><p>Hello.</p></main></body></html>",
      headers: { "content-type": "text/html" },
    }],
  });
  await runCli(["okf", "export", "https://a.example/start", "--content", "--out", out, "--json"], io);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "https://a.example/start");
  assert.equal(requests[0].options.headers.Authorization, undefined);
  assert.equal(JSON.parse(stdout()).credits, 0);
});

test("validateApiBaseUrl returns the normalized address and isLoopbackHost is strict", () => {
  assert.equal(validateApiBaseUrl(" https://Engine.Example.com/ "), "https://engine.example.com");
  assert.equal(validateApiBaseUrl("https://engine.example.com:443"), "https://engine.example.com");
  assert.equal(validateApiBaseUrl("http://127.1:8000"), "http://127.0.0.1:8000");
  assert.equal(validateApiBaseUrl(DEFAULT_API_BASE_URL), DEFAULT_API_BASE_URL);
  assert.throws(() => validateApiBaseUrl(undefined), /Invalid API base URL/);
  assert.throws(() => validateApiBaseUrl(""), /Invalid API base URL/);

  for (const host of ["localhost", "LOCALHOST", "127.0.0.1", "127.255.255.254", "::1", "[::1]"]) {
    assert.equal(isLoopbackHost(host), true, host);
  }
  for (const host of ["", "0.0.0.0", "128.0.0.1", "localhost.", "localhost.example.com", "engine.localhost", "::ffff:127.0.0.1", "127.example.com"]) {
    assert.equal(isLoopbackHost(host), false, host);
  }
});

test("creates visibility run with repeated prompts and platforms", async () => {
  const { io, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        run_id: "vis_123",
        status: "queued",
        estimated_credits: "2.00",
        reserved_credits: "2.00",
      },
    }],
  });
  await runCli([
    "visibility",
    "run",
    "https://example.com",
    "--brand",
    "Example",
    "--prompt",
    "first prompt",
    "--prompt",
    "second prompt",
    "--platform",
    "perplexity",
  ], io);
  assert.equal(new URL(requests[0].url).pathname, "/v1/visibility/runs");
  const body = JSON.parse(requests[0].options.body);
  assert.deepEqual(body.prompts, ["first prompt", "second prompt"]);
  assert.deepEqual(body.platforms, ["perplexity"]);
  assert.equal(body.target_entity, "Example");
});

test("visibility run human output includes next status commands", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        run_id: "vis_123",
        status: "queued",
        url: "https://example.com",
        target_entity: "Example",
        platforms: ["perplexity"],
        prompt_count: 2,
        probe_count: 2,
        billing: {
          status: "reserved",
          estimated_credits: "2.00",
          reserved_credits: "2.00",
        },
      },
    }],
  });
  await runCli([
    "visibility",
    "run",
    "https://example.com",
    "--brand",
    "Example",
    "--prompt",
    "first prompt",
    "--prompt",
    "second prompt",
    "--platform",
    "perplexity",
  ], io);
  assert.match(stdout(), /AI Visibility/);
  assert.match(stdout(), /Run ID\s+vis_123/);
  assert.match(stdout(), /Prompts\s+2/);
  assert.match(stdout(), /Probes\s+2/);
  assert.match(stdout(), /Reserved credits\s+2\.00/);
  assert.match(stdout(), /sleepwalker visibility status 'vis_123' --results/);
});

test("visibility run --json returns untouched API payload", async () => {
  const body = {
    run_id: "vis_json",
    status: "queued",
    nested: { ok: true },
  };
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli([
    "visibility",
    "run",
    "https://example.com",
    "--brand",
    "Example",
    "--prompt",
    "first prompt",
    "--platform",
    "perplexity",
    "--json",
  ], io);
  assert.deepEqual(JSON.parse(stdout()), body);
});

test("suggested visibility command shell-quotes untrusted values", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        prompts: ["What's the best package registry? $(say bad)\u001b[31m"],
      },
    }],
  });
  await runCli([
    "visibility",
    "suggest-prompts",
    "https://example.com/path?a=$(say bad)",
    "--brand",
    "NPM'; rm -rf / #",
  ], io);
  assert.doesNotMatch(stdout(), /\u001b/);
  assert.match(stdout(), /sleepwalker visibility run 'https:\/\/example\.com\/path\?a=\$\(say bad\)' --brand 'NPM'\\''; rm -rf \/ #'/);
  assert.match(stdout(), /--prompt 'What'\\''s the best package registry\? \$\(say bad\)\[31m'/);
});

test("colors run status in human output when color is forced", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test", FORCE_COLOR: "1" },
    responses: [{
      status: 200,
      body: {
        run_id: "vis_123",
        status: "queued",
        estimated_credits: "2.00",
        reserved_credits: "2.00",
      },
    }],
  });
  await runCli([
    "visibility",
    "run",
    "https://example.com",
    "--brand",
    "Example",
    "--prompt",
    "first prompt",
    "--platform",
    "perplexity",
  ], io);
  assert.match(stdout(), /\u001b\[/);
  assert.match(stdout(), /queued/);
});

test("watch treats partially completed visibility run as terminal", async () => {
  const { io, stdout, requests, sleeps } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [
      {
        status: 200,
        body: {
          run_id: "vis_123",
          status: "queued",
          skipped_probe_count: 2,
          skipped_reason: "insufficient_credits",
        },
      },
      {
        status: 200,
        body: {
          run_id: "vis_123",
          status: "running",
        },
      },
      {
        status: 200,
        body: {
          run_id: "vis_123",
          status: "partially_completed",
          settled_credits: "1.00",
        },
      },
    ],
  });
  await runCli([
    "visibility",
    "run",
    "https://example.com",
    "--brand",
    "Example",
    "--prompt",
    "first prompt",
    "--platform",
    "perplexity",
    "--watch",
  ], io);
  assert.equal(requests.length, 3);
  assert.equal(new URL(requests[1].url).pathname, "/v1/visibility/runs/vis_123");
  assert.deepEqual(sleeps, [5000]);
  assert.match(stdout(), /partially_completed/);
  assert.match(stdout(), /^Skipped probes\s+2 \(not enough credits\)$/m);
});

test("watch timeout returns structured JSON payload", async () => {
  const { io, stdout, sleeps } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [
      {
        status: 200,
        body: {
          run_id: "vis_123",
          status: "queued",
        },
      },
      {
        status: 200,
        body: {
          run_id: "vis_123",
          status: "running",
        },
      },
    ],
  });
  await assert.rejects(
    () => runCli([
      "visibility",
      "run",
      "https://example.com",
      "--brand",
      "Example",
      "--prompt",
      "first prompt",
      "--platform",
      "perplexity",
      "--watch",
      "--json",
      "--max-wait-seconds",
      "1",
    ], io),
    /still running after 1s/,
  );
  assert.deepEqual(sleeps, [5000]);
  const parsed = JSON.parse(stdout());
  assert.equal(parsed.timed_out, true);
  assert.equal(parsed.run_id, "vis_123");
  assert.equal(parsed.last_status, "running");
});

test("accepts --url for action commands", async () => {
  const { io, stdout, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        url: "https://example.com",
        overall_score: 81,
        overall_band: "Good",
      },
    }],
  });
  await runCli(["ci", "score", "--url", "https://example.com"], io);
  assert.equal(new URL(requests[0].url).pathname, "/v1/content-intelligence/content/score");
  const body = JSON.parse(requests[0].options.body);
  assert.equal(body.url, "https://example.com");
  assert.match(stdout(), /81 - Good/);
});

test("page serialize summarizes human output and preserves JSON payload", async () => {
  const dangerousContent = "## Page: Example\u001b]52;c;Y2xpcGJvYXJk\u0007\n\nUseful\u001b[2J content\r\u202E for agents.\nNext";
  const body = {
    serialization: {
      url: "https://example.com",
      http_status: 200,
      content_view: dangerousContent,
      content_view_chars: dangerousContent.length,
      billing: {
        status: "settled",
        settled_credits: "1.00",
      },
    },
  };
  const human = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["page", "serialize", "https://example.com"], human.io);
  assert.match(human.stdout(), /Page serialized/);
  // The page has a margin, so its "Next" is not taken for one of the CLI.
  assert.match(human.stdout(), /^Preview\n {2}## Page: Example\S*\n\n {2}Useful\[2J content for agents\.\n {2}Next\n\nNext\n/m);
  assert.doesNotMatch(human.stdout(), /\u001b|\u0007|\r|\u202E/);
  assert.match(human.stdout(), /sleepwalker page serialize 'https:\/\/example\.com' --json/);

  const json = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["page", "serialize", "https://example.com", "--json"], json.io);
  assert.deepEqual(JSON.parse(json.stdout()), body);
  assert.match(json.stdout(), /\\u001b|\\u0007/);
});

test("ci score human output includes recommendations and next commands", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        overall_score: 81,
        overall_band: "Good",
        page_type: "Homepage",
        trend_source: "generated",
        freshness: { score: 78, reasoning: "Updated this year." },
        sufficiency: { score: 82, verdict: "sufficient", reasoning: "Every topic is covered." },
        top_recommendations: ["Add clearer proof points\u001b[31m", "Show benchmark views"],
        billing: {
          status: "settled",
          settled_credits: "3.00",
        },
      },
    }],
  });
  await runCli(["ci", "score", "https://example.com"], io);
  assert.match(stdout(), /Content score/);
  assert.match(stdout(), /81 - Good/);
  assert.match(stdout(), /^Depth\s+82 - sufficient$/m);
  assert.match(stdout(), /^Freshness\s+78$/m);
  assert.match(stdout(), /Top recommendations/);
  assert.doesNotMatch(stdout(), /\u001b/);
  assert.match(stdout(), /Settled credits\s+3\.00/);
  assert.match(stdout(), /sleepwalker ci run 'https:\/\/example\.com' --depth full/);
});

// The engine wraps one-off action results: {"content_score": {...}} and
// {"prompt_suggestion": {...}}. Human output reads inside the wrapper, and
// --json still prints the response as the engine sent it.
test("ci score reads the engine's content_score wrapper", async () => {
  const body = {
    content_score: {
      url: "https://www.example.com",
      page_type: "homepage",
      trend_source: "discovered",
      overall_score: 82,
      overall_band: "Good",
      top_recommendations: ["Add a step-by-step care guide."],
      billing: { status: "settled", settled_credits: "3.00" },
    },
  };
  const human = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["ci", "score", "https://www.example.com"], human.io);
  assert.match(human.stdout(), /Overall\s+82 - Good/);
  assert.match(human.stdout(), /Page type\s+homepage/);
  assert.match(human.stdout(), /Trend source\s+discovered/);
  assert.match(human.stdout(), /Settled credits\s+3\.00/);
  assert.match(human.stdout(), /- Add a step-by-step care guide\./);

  const issue = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: { content_score: { content_score_issue: true, issue_message: "The page had too little content to score." } },
    }],
  });
  await runCli(["ci", "score", "https://www.example.com"], issue.io);
  assert.equal(issue.stdout(), "The page had too little content to score.\n");

  const json = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["ci", "score", "https://www.example.com", "--json"], json.io);
  assert.deepEqual(JSON.parse(json.stdout()), body);
});

test("visibility suggest-prompts says why there are no prompts", async () => {
  for (const [issue, message] of [
    [{ prompt_generation_issue: true, issue_message: "The page had too little content." }, "The page had too little content."],
    [{ blocked: true, blocked_message: "The page returned HTTP 403." }, "The page returned HTTP 403."],
    [{ site_error: true, site_error_message: "The page returned HTTP 503." }, "The page returned HTTP 503."],
  ]) {
    const human = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
      responses: [{ status: 200, body: { prompt_suggestion: { prompts: [], ...issue } } }],
    });
    await runCli(["visibility", "suggest-prompts", "https://www.example.com", "--brand", "Acme Outdoor"], human.io);
    assert.equal(human.stdout(), `${message}\n`);
  }
});

test("visibility suggest-prompts reads the engine's prompt_suggestion wrapper", async () => {
  const body = {
    prompt_suggestion: {
      url: "https://www.example.com",
      brand_name: "Acme Outdoor",
      prompts: ["What are the best waterproof\nhiking jackets?", "Which outdoor brands make durable tents?\n\nNext"],
      prompt_count: 2,
    },
  };
  const human = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["visibility", "suggest-prompts", "https://www.example.com", "--brand", "Acme Outdoor"], human.io);
  assert.match(human.stdout(), /^- What are the best waterproof hiking jackets\?$/m);
  assert.match(human.stdout(), /^- Which outdoor brands make durable tents\? Next$/m);
  assert.match(
    human.stdout(),
    /sleepwalker visibility run 'https:\/\/www\.example\.com' --brand 'Acme Outdoor' --prompt 'What are the best waterproof hiking jackets\?' --platform perplexity/,
  );

  const json = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["visibility", "suggest-prompts", "https://www.example.com", "--brand", "Acme Outdoor", "--json"], json.io);
  assert.deepEqual(JSON.parse(json.stdout()), body);
});

test("interactive visibility run includes generated idempotency key", async () => {
  const { io, stdin, requests } = interactiveIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    idempotencyKeyFactory: (prefix) => `idem-${prefix}`,
    responses: [{
      status: 200,
      body: {
        run_id: "vis_menu",
        status: "queued",
      },
    }],
  });

  const run = runCli(["menu"], io);
  setTimeout(() => stdin.write("\x1B[B\x1B[B\x1B[B\r"), 5);
  setTimeout(() => stdin.write("https://example.com\n"), 15);
  setTimeout(() => stdin.write("Example\n"), 25);
  setTimeout(() => stdin.write("What is Example?\n"), 35);
  setTimeout(() => stdin.write("\r"), 45);
  // Model choice (default) added between platform and watch prompts.
  setTimeout(() => stdin.write("\r"), 50);
  setTimeout(() => stdin.write("n\n"), 55);
  setTimeout(() => stdin.write("y\n"), 65);
  setTimeout(() => stdin.write("\n"), 75);
  setTimeout(() => stdin.write("q"), 85);

  await run;
  assert.equal(new URL(requests[0].url).pathname, "/v1/visibility/runs");
  const body = JSON.parse(requests[0].options.body);
  assert.equal(body.idempotency_key, "idem-visibility-run");
  assert.equal(body.models, undefined);
});

test("visibility run maps --model flags to the models object", async () => {
  const { io, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body: { run_id: "vis_1", status: "queued" } }],
  });
  await runCli([
    "visibility", "run", "https://example.com",
    "--brand", "Example",
    "--prompt", "What is Example?",
    "--platform", "openai",
    "--model", "latest",
  ], io);
  const body = JSON.parse(requests[0].options.body);
  assert.deepEqual(body.models, { openai: "latest" });
});

test("visibility run rejects bare --model with multiple platforms", async () => {
  const { io } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [],
  });
  await assert.rejects(
    () => runCli([
      "visibility", "run", "https://example.com",
      "--brand", "Example",
      "--prompt", "What is Example?",
      "--platform", "openai,perplexity",
      "--model", "latest",
    ], io),
    /Ambiguous --model/,
  );
});

test("finds reports by URL", async () => {
  const { io, stdout, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 200,
      body: {
        url: "https://example.com",
        days: 30,
        match_count: 1,
        matches: [{
          test: {
            id: "test_123",
            test_type: "ai_citations",
            name: "Homepage",
            url: "https://example.com",
          },
          runs: [{
            id: "run_123",
            status: "completed",
            overall_band: "Good",
          }],
        }],
      },
    }],
  });
  await runCli(["reports", "by-url", "https://example.com", "--type", "ai_citations", "--days", "30"], io);
  const requestUrl = new URL(requests[0].url);
  assert.equal(requestUrl.pathname, "/v1/reports/by-url");
  assert.equal(requestUrl.searchParams.get("url"), "https://example.com");
  assert.equal(requestUrl.searchParams.get("test_type"), "ai_citations");
  assert.equal(requestUrl.searchParams.get("days"), "30");
  assert.match(stdout(), /Homepage/);
});

test("prints JSON errors for API failures", async () => {
  const { io, stdout } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{
      status: 402,
      body: { detail: { error: "insufficient_credits", required_credits: 5, available_credits: 1.5 } },
    }],
  });
  await assert.rejects(
    () => runCli(["ci", "run", "https://example.com", "--json"], io),
    /Not enough credits: this needs 5 and 1\.5 are left\./,
  );
  assert.match(stdout(), /"error": "insufficient_credits"/);
});

test("prints the reason the engine gives for an error", async () => {
  const refusedRun = {
    action_decision_id: "d1", required_scope: "visibility:runs:create", estimated_credits: "3.00", probe_count: 3, errors: [],
  };
  const addCredits = "Credits are the spending limit of an account. "
    + `To add some, run this in the Sleepwalker folder on the server: ${ADD_CREDITS_COMMAND}`;
  const cases = [
    [400, { message: "schedule can be daily, weekly or off", reason: "invalid_saved_test", field: "schedule" }, "schedule can be daily, weekly or off"],
    [404, "Test not found", "Test not found"],
    [422, [
      { loc: ["body", "alert_threshold"], msg: "Input should be a valid integer" },
      { loc: ["body"], msg: "Field required" },
    ], "alert_threshold: Input should be a valid integer; Field required"],
    [402, { error: "insufficient_credits", required_credits: 5, available_credits: 0 }, `Not enough credits: this needs 5 and 0 are left. ${addCredits}`],
    [402, { ...refusedRun, reason: "insufficient_credits" }, `Not enough credits: this needs 3.00. ${addCredits}`],
    [400, { ...refusedRun, reason: "invalid_request", errors: ["unsupported_platform"] }, "invalid_request: unsupported_platform"],
    [403, { ...refusedRun, reason: "user_suspended" }, "user_suspended"],
    [429, { error: "rate_limited", limit_per_hour: 300 },
      "Too many requests: the engine allows 300 per hour for each API key. API_KEY_RATE_LIMIT_PER_HOUR on the server changes that."],
    [500, undefined, "Sleepwalker API returned HTTP 500"],
    [403, "API key is missing required scope", `This API key is not allowed to do this. Make a new key on the server, without --read-only: ${CREATE_KEY_COMMAND}`],
  ];
  for (const [status, detail, message] of cases) {
    const { io } = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
      responses: [{ status, body: { detail } }],
    });
    await assert.rejects(() => runCli(["tests", "show", "test_123"], io), { message, status });
  }
});

test("says so when the server does not know a command", async () => {
  const message = "The server at http://localhost:8000 does not know this command. Either its Sleepwalker is too old, "
    + "because the commands for saved tests need version 0.2.0, or this is not the address of the engine.";
  const answers = [
    // Version 0.1.0 has no route for these, or keeps it for its web console.
    [["tests", "results", "test_123"], 404, JSON.stringify({ detail: "Not Found" })],
    [["tests", "delete", "test_123", "--yes"], 405, JSON.stringify({ detail: "Method Not Allowed" })],
    [["tests", "run", "test_123"], 401, JSON.stringify({ detail: "Invalid or expired token" })],
    // Another server, such as the MCP server, or a proxy that blocks the path.
    [["credits"], 404, "Not Found"],
    [["credits"], 405, "<html>Not allowed</html>"],
    [["credits"], 404, ""],
  ];
  for (const [argv, status, text] of answers) {
    const { io } = memoryIo({ env: { SLEEPWALKER_API_KEY: "sw_api_live_test" } });
    io.fetch = async () => new Response(text, { status });
    await assert.rejects(() => runCli(argv, io), { message, status });
  }
  const { io } = memoryIo({ env: { SLEEPWALKER_API_KEY: "sw_api_live_test" } });
  io.fetch = async () => new Response("<html>Bad gateway</html>", { status: 502 });
  await assert.rejects(() => runCli(["credits"], io), { message: "Sleepwalker API returned HTTP 502" });
});

// --- saved tests ---

const SAVED_TEST = {
  id: "test_123",
  name: "Weekly brand check",
  url: "https://www.example.com",
  test_type: "ai_citations",
  schedule: "weekly",
  status: "good",
  last_run: "2026-12-20T08:00:00+00:00",
  brand_name: "Acme Outdoor",
  prompt_count: 2,
  prompts: ["best tents?", "best jackets, for rain?"],
  platforms: ["openai", "perplexity"],
  models: { openai: "latest" },
  competitors: ["Peak Gear"],
  tags: ["brand"],
  language: "en",
  country: "US",
  alert_threshold: 20,
  notify: true,
};

function savedTestIo(...responses) {
  return memoryIo({ env: { SLEEPWALKER_API_KEY: "sw_api_live_test" }, responses });
}

test("tests list sends its filters and prints the command for the next page", async () => {
  const { prompts, ...listed } = SAVED_TEST;
  const { io, stdout, requests } = savedTestIo({
    status: 200,
    body: {
      tests: [listed, { ...listed, id: "test_122", schedule: null, name: "Two\nlines" }],
      has_more: true,
      next_starting_after: "test_122",
    },
  });
  await runCli(["tests", "list", "--limit", "2", "--type", "ai_citations", "--brand", "Acme Outdoor", "--starting-after", "test_124"], io);
  const url = new URL(requests[0].url);
  assert.equal(url.pathname, "/v1/tests");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    limit: "2", test_type: "ai_citations", brand_name: "Acme Outdoor", starting_after: "test_124",
  });
  assert.match(stdout(), /^test_123  ai_citations  weekly  Weekly brand check  https:\/\/www\.example\.com$/m);
  assert.match(stdout(), /^test_122  ai_citations  no schedule  Two lines  https/m);
  assert.match(stdout(), /sleepwalker tests list --limit '2' --type 'ai_citations' --brand 'Acme Outdoor' --starting-after 'test_122'/);
});

test("tests show prints one saved test and keeps its text harmless", async () => {
  const { io, stdout, requests } = savedTestIo({
    status: 200,
    body: { test: { ...SAVED_TEST, name: "Weekly\u001b[31m\ncheck", prompts: ["best \u001b]0;x\u0007tents?", "best jackets,\nfor rain?"] } },
  });
  await runCli(["tests", "show", "a/../b"], io);
  assert.equal(new URL(requests[0].url).pathname, "/v1/tests/a%2F..%2Fb");
  assert.equal(requests[0].options.method, "GET");
  assert.doesNotMatch(stdout(), /[\u001b\u0007]/);
  for (const line of [
    /^Name\s+Weekly\[31m check$/m,
    /^Schedule\s+weekly$/m,
    /^Last run\s+2026-12-20T08:00:00\+00:00$/m,
    /^Platforms\s+openai, perplexity$/m,
    /^Models\s+openai=latest$/m,
    /^Alert email\s+when the mention rate falls by 20 points or more$/m,
    /^- best jackets, for rain\?$/m,
  ]) {
    assert.match(stdout(), line);
  }
});

test("tests show explains when an alert email is sent", async () => {
  for (const [fields, text] of [
    [{ test_type: "content_intelligence", alert_threshold: 55 }, "when the score is below 55"],
    [{ alert_threshold: 20, notify: false }, "off (threshold 20)"],
    [{ alert_threshold: null }, "off (no threshold)"],
  ]) {
    const { io, stdout } = savedTestIo({ status: 200, body: { test: { ...SAVED_TEST, ...fields } } });
    await runCli(["tests", "show", "test_123"], io);
    assert.ok(stdout().includes(`Alert email  ${text}\n`), stdout());
  }
});

test("tests create sends every typed option under its API name", async () => {
  const { io, stdout, requests } = savedTestIo({ status: 201, body: { test: SAVED_TEST } });
  await runCli([
    "tests", "create", "--type", "ai_citations", "--name", "Weekly brand check", "--url", "https://www.example.com",
    "--schedule", "weekly", "--brand", "Acme Outdoor", "--prompt", "best tents?", "--prompt", "best jackets?",
    "--platform", "openai", "--platform", "perplexity", "--model", "openai=latest", "--competitor", "Peak Gear",
    "--tag", "brand,weekly", "--language", "de", "--country", "DE", "--alert-threshold", "15", "--no-notify",
  ], io);
  assert.equal(requests[0].options.method, "POST");
  assert.equal(new URL(requests[0].url).pathname, "/v1/tests");
  assert.deepEqual(JSON.parse(requests[0].options.body), {
    test_type: "ai_citations",
    name: "Weekly brand check",
    url: "https://www.example.com",
    schedule: "weekly",
    brand_name: "Acme Outdoor",
    prompts: ["best tents?", "best jackets?"],
    platforms: ["openai", "perplexity"],
    models: { openai: "latest" },
    competitors: ["Peak Gear"],
    tags: ["brand", "weekly"],
    language: "de",
    country: "DE",
    alert_threshold: 15,
    notify: false,
  });
  assert.match(stdout(), /Saved test created/);
  assert.match(stdout(), /sleepwalker tests run 'test_123'/);
});

test("tests create sends nothing that was not typed", async () => {
  const visibility = savedTestIo({ status: 201, body: { test: SAVED_TEST } });
  const promptFile = path.join(okfTmpDir(), "prompts.txt");
  fs.writeFileSync(promptFile, "best tents, for two?\n\nbest jackets?\n");
  await runCli([
    "tests", "create", "--type", "ai_citations", "--name", "Brand", "--url", "https://www.example.com",
    "--brand", "Acme", "--prompt-file", promptFile, "--json",
  ], visibility.io);
  assert.deepEqual(JSON.parse(visibility.requests[0].options.body), {
    test_type: "ai_citations", name: "Brand", url: "https://www.example.com", brand_name: "Acme",
    prompts: ["best tents, for two?", "best jackets?"],
  });
  assert.deepEqual(JSON.parse(visibility.stdout()), { test: SAVED_TEST });

  const content = savedTestIo({ status: 201, body: { test: SAVED_TEST } });
  await runCli(["tests", "create", "--type", "content_intelligence", "--name", "Home", "--url", "https://www.example.com"], content.io);
  assert.deepEqual(JSON.parse(content.requests[0].options.body), {
    test_type: "content_intelligence", name: "Home", url: "https://www.example.com",
  });
});

test("tests update sends only what changes, and can clear or stop things", async () => {
  for (const [options, body] of [
    [["--schedule", "daily"], { schedule: "daily" }],
    [["--schedule", "none"], { schedule: null }],
    [["--alert-threshold", "none"], { alert_threshold: null }],
    [["--alert-threshold", "0", "--notify"], { alert_threshold: 0, notify: true }],
    [["--tag", "", "--competitor", "", "--model", ""], { tags: [], competitors: [], models: {} }],
    [["--platform", "openai", "--model", "latest"], { platforms: ["openai"], models: { openai: "latest" } }],
    [["--name", "New name", "--prompt", "best tents?"], { name: "New name", prompts: ["best tents?"] }],
  ]) {
    const { io, stdout, requests } = savedTestIo({ status: 200, body: { test: SAVED_TEST } });
    await runCli(["tests", "update", "test_123", ...options], io);
    assert.equal(requests[0].options.method, "PATCH");
    assert.equal(new URL(requests[0].url).pathname, "/v1/tests/test_123");
    assert.deepEqual(JSON.parse(requests[0].options.body), body);
    assert.match(stdout(), /Saved test updated/);
  }
});

test("saved test commands refuse a mistake before sending anything", async () => {
  const create = ["create", "--type", "ai_citations", "--name", "Brand", "--url", "https://www.example.com", "--brand", "Acme"];
  const complete = [...create, "--prompt", "best tents?"];
  for (const [args, message] of [
    [["constructor"], /Usage: sleepwalker tests list \| show/],
    [["create"], /Missing --type/],
    [["create", "--type", "ai_citations", "--url", "https://www.example.com"], /Missing --name/],
    [["create", "--type", "content_intelligence", "--name", "Home"], /Missing --url/],
    [["create", "--type", "ai_citations", "--name", "Brand", "--url", "https://www.example.com"], /Missing --brand/],
    [create, /Missing --prompt/],
    // Without a platform the engine asks every platform, so a mistake with
    // this option must not count as none.
    [[...complete, "--platfrom", "openai"], /Unknown option for tests create: --platfrom/],
    [[...complete, "--platform"], /--platform needs a value/],
    [[...complete, "--platform", ""], /--platform needs a value/],
    [[...create, "--prompt", "best", "tents?"], /Unexpected argument: tents\?/],
    [[...create, "--prompt"], /--prompt needs a value/],
    [[...complete, "--model", "latest"], /Ambiguous --model latest/],
    [[...complete, "--alert-threshold", "ten"], /--alert-threshold takes a whole number/],
    [[...complete, "--alert-threshold", "-5"], /--alert-threshold takes a whole number/],
    [[...complete, "--notify", "--no-notify"], /not both/],
    [["update"], /Usage: sleepwalker tests update <test_id>/],
    [["update", "test_123"], /Nothing to change/],
    [["update", "test_123", "--name"], /--name needs a value/],
    [["update", "test_123", "--type", "content_intelligence"], /Unknown option for tests update: --type/],
    [["show"], /Usage: sleepwalker tests show <test_id>/],
    [["run", "test_123", "--platform", "openai"], /Unknown option for tests run: --platform/],
    [["delete", "--yes"], /Usage: sleepwalker tests delete <test_id>/],
    [["delete", "test_123", "test_124", "--yes"], /Unexpected argument: test_124/],
    [["delete", "test_123", "--yes=false"], /--yes takes no value/],
    [["delete", "test_123"], /Nothing was deleted\. Add --yes/],
    [["delete", "test_123", "--json"], /Nothing was deleted\. Add --yes/],
  ]) {
    const { io, requests } = savedTestIo();
    await assert.rejects(() => runCli(["tests", ...args], io), message, args.join(" "));
    assert.equal(requests.length, 0, args.join(" "));
  }
});

test("tests delete works with --yes before or after the test ID", async () => {
  for (const args of [["test_123", "--yes"], ["--yes", "test_123"]]) {
    const { io, stdout, requests } = savedTestIo({ status: 200, body: { deleted: true, test_id: "test_123" } });
    await runCli(["tests", "delete", ...args], io);
    assert.equal(requests.length, 1);
    assert.equal(requests[0].options.method, "DELETE");
    assert.equal(new URL(requests[0].url).pathname, "/v1/tests/test_123");
    assert.match(stdout(), /Deleted saved test test_123/);
  }
});

test("tests delete asks in a terminal and names the saved test", async () => {
  for (const [typed, methods] of [["y\n", ["GET", "DELETE"]], ["n\n", ["GET"]], ["\n", ["GET"]]]) {
    const session = interactiveIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
      responses: [
        { status: 200, body: { test: { ...SAVED_TEST, name: "Weekly\nbrand check" } } },
        { status: 200, body: { deleted: true, test_id: "test_123" } },
      ],
    });
    const run = runCli(["tests", "delete", "test_123"], session.io);
    await answer(session, "[y/N]", typed);
    await run;
    assert.match(session.stdout(), /Delete the saved test "Weekly brand check" with all its runs and results\?/);
    assert.deepEqual(session.requests.map((request) => request.options.method), methods);
  }
});

test("tests run starts the saved test and waits for the result", async () => {
  const result = {
    test_id: "test_123",
    test_type: "ai_citations",
    status: "good",
    explanation: "Acme Outdoor was mentioned in 3 of 4 answers.",
    url: "https://www.example.com",
    timestamp: "2026-12-23T08:00:00+00:00",
    run_id: "run_1",
    overall_score: 75,
    overall_band: "Good",
    ca_result: {},
    billing: { status: "settled", reserved_credits: "2.00", settled_credits: "2.00", released_credits: "0.00" },
  };
  const human = savedTestIo({ status: 200, body: result });
  await runCli(["tests", "run", "test_123"], human.io);
  assert.equal(human.requests[0].options.method, "POST");
  assert.equal(human.requests[0].options.body, undefined);
  assert.equal(new URL(human.requests[0].url).pathname, "/v1/tests/test_123/run");
  assert.match(human.stdout(), /This can take several minutes/);
  assert.match(human.stdout(), /^Settled credits\s+2\.00$/m);
  assert.match(human.stdout(), /Acme Outdoor was mentioned in 3 of 4 answers\./);

  const json = savedTestIo({ status: 200, body: result });
  await runCli(["tests", "run", "test_123", "--json"], json.io);
  assert.deepEqual(JSON.parse(json.stdout()), result);
});

test("tests run explains a run that outlasts the time limit of Node", async () => {
  const { io, stdout } = savedTestIo({ error: { message: "fetch failed", cause: { code: "UND_ERR_HEADERS_TIMEOUT" } } });
  await assert.rejects(
    () => runCli(["tests", "run", "test_123", "--json"], io),
    /It goes on in the engine\. Read the results later with `sleepwalker tests results test_123`/,
  );
  assert.deepEqual(JSON.parse(stdout()), { timed_out: true, test_id: "test_123" });
});

test("a command says when the engine does not answer", async () => {
  const error = { message: "fetch failed", cause: { code: "ECONNREFUSED" } };
  const text = /No answer from the engine at http:\/\/localhost:8000 \(ECONNREFUSED\)\. Check that it runs, and set its address with/;
  for (const args of [["credits"], ["tests", "run", "test_123"]]) {
    await assert.rejects(() => runCli(args, savedTestIo({ error }).io), text);
  }
  const doctor = savedTestIo({ error });
  await assert.rejects(() => runCli(["doctor"], doctor.io), /found setup issues/);
  assert.match(doctor.stdout(), text);
});

// --- okf export --technical handler ---

const TECH_PAGE = `<!doctype html><html><head>
<title>Start Page</title>
<meta name="description" content="A start page.">
<meta name="robots" content="index">
<script type="application/ld+json">{"@type":"WebSite","name":"Start"}</script>
</head><body><main><h1>Start</h1><p>Hello world content.</p></main></body></html>`;

function okfTmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-okf-test-"));
}

test("okf export by default captures the redirect chain with a single page fetch", async () => {
  const out = okfTmpDir();
  const { io, stdout, requests } = memoryIo({
    responses: [
      { status: 301, headers: { location: "/landing" } },
      { status: 200, body: TECH_PAGE, headers: { "content-type": "text/html; charset=utf-8", "x-robots-tag": "noai", server: "edge-1" } },
    ],
  });
  await runCli(["okf", "export", "https://a.example/start", "--out", out, "--json"], io);

  // Fetch behavior: manual redirects hop by hop, and nothing else. The
  // technical snapshot is strictly page extraction, no side requests.
  assert.equal(requests.length, 2);
  assert.equal(requests[0].options.redirect, "manual");
  assert.equal(requests[0].url, "https://a.example/start");
  const pkg = JSON.parse(fs.readFileSync(new URL("../package.json", import.meta.url), "utf8"));
  assert.equal(
    requests[0].options.headers["user-agent"],
    `SleepwalkerCLI-OKF/${pkg.version} (+https://github.com/followanton/sleepwalker)`,
  );
  assert.equal(requests[1].url, "https://a.example/landing");

  const payload = JSON.parse(stdout());
  assert.equal(payload.content, true);
  assert.equal(payload.technical, true);
  assert.equal(payload.concepts, 2);
  assert.equal(payload.credits, 0);

  const technicalFile = fs.readFileSync(path.join(out, "page-landing-technical.md"), "utf8");
  assert.match(technicalFile, /\ntype: "TechnicalSnapshot"\n/);
  assert.match(technicalFile, /1\. HTTP 301 https:\/\/a\.example\/start/);
  assert.match(technicalFile, /2\. HTTP 200 https:\/\/a\.example\/landing/);
  assert.match(technicalFile, /X-Robots-Tag header: noai/);
  assert.doesNotMatch(technicalFile, /robots\.txt/);
  assert.doesNotMatch(technicalFile, /llms\.txt/);
  assert.match(technicalFile, /"@type":"WebSite"/);

  const contentFile = fs.readFileSync(path.join(out, "page-landing.md"), "utf8");
  assert.match(contentFile, /## See also\n- \[Technical snapshot: Start Page\]\(\/page-landing-technical\.md\)/);
});

test("okf export --technical fails hard past the redirect hop cap", async () => {
  const out = okfTmpDir();
  const hops = Array.from({ length: 12 }, () => ({ status: 301, headers: { location: "/loop" } }));
  const { io } = memoryIo({ responses: hops });
  await assert.rejects(
    () => runCli(["okf", "export", "https://a.example/start", "--technical", "--out", out], io),
    /more than 10 redirects/,
  );
});

test("okf export --technical is technical-only with a single page fetch", async () => {
  const out = okfTmpDir();
  const { io, stdout, requests } = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE, headers: { "content-type": "text/html" } }],
  });
  await runCli(["okf", "export", "https://a.example/start", "--technical", "--out", out, "--json"], io);
  assert.equal(requests.length, 1);
  const payload = JSON.parse(stdout());
  assert.equal(payload.technical, true);
  assert.equal(payload.content, false);
  assert.equal(payload.concepts, 1);
  assert.deepEqual(fs.readdirSync(out).sort(), ["index.md", "log.md", "page-start-technical.md"]);
  const technicalOnly = fs.readFileSync(path.join(out, "page-start-technical.md"), "utf8");
  assert.doesNotMatch(technicalOnly, /## See also/);
  assert.match(technicalOnly, /Meta robots: index/);
});

test("okf export --content keeps the lightweight single-fetch behavior", async () => {
  const out = okfTmpDir();
  const { io, stdout, requests } = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE, headers: { "content-type": "text/html" } }],
  });
  await runCli(["okf", "export", "https://a.example/start", "--content", "--out", out, "--json"], io);
  assert.equal(requests.length, 1); // one GET, no robots or llms fetch
  assert.equal(requests[0].options.redirect, "manual");
  const payload = JSON.parse(stdout());
  assert.equal(payload.content, true);
  assert.equal(payload.technical, false);
  assert.equal(payload.concepts, 1);
  assert.deepEqual(fs.readdirSync(out).sort(), ["index.md", "log.md", "page-start.md"]);
  const contentFile = fs.readFileSync(path.join(out, "page-start.md"), "utf8");
  assert.doesNotMatch(contentFile, /## See also/);
});

test("okf export with both mode flags exports both concepts", async () => {
  const out = okfTmpDir();
  const { io, stdout } = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE, headers: { "content-type": "text/html" } }],
  });
  await runCli(
    ["okf", "export", "https://a.example/start", "--content", "--technical", "--out", out, "--json"],
    io,
  );
  const payload = JSON.parse(stdout());
  assert.equal(payload.content, true);
  assert.equal(payload.technical, true);
  assert.equal(payload.concepts, 2);
  assert.deepEqual(
    fs.readdirSync(out).sort(),
    ["index.md", "log.md", "page-start-technical.md", "page-start.md"],
  );
});

test("okf export recovers the URL when a mode flag is typed before it", async () => {
  const out = okfTmpDir();
  const technicalFirst = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE, headers: { "content-type": "text/html" } }],
  });
  await runCli(
    ["okf", "export", "--technical", "https://a.example/start", "--out", out, "--json"],
    technicalFirst.io,
  );
  const technicalPayload = JSON.parse(technicalFirst.stdout());
  assert.equal(technicalPayload.technical, true);
  assert.equal(technicalPayload.content, false);
  assert.equal(technicalPayload.url, "https://a.example/start");

  const contentOut = okfTmpDir();
  const contentFirst = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE, headers: { "content-type": "text/html" } }],
  });
  await runCli(
    ["okf", "export", "--content", "https://a.example/start", "--out", contentOut, "--json"],
    contentFirst.io,
  );
  const contentPayload = JSON.parse(contentFirst.stdout());
  assert.equal(contentPayload.content, true);
  assert.equal(contentPayload.technical, false);
  assert.equal(contentPayload.url, "https://a.example/start");
});

// Exports the test page to `out`. `flags` is the rest of the command line.
async function okfExport(out, flags = [], title = "Start Page") {
  const { io, stdout } = memoryIo({
    responses: [{ status: 200, body: TECH_PAGE.replace("Start Page", title), headers: { "content-type": "text/html" } }],
  });
  await runCli(["okf", "export", "https://a.example/start", "--out", out, ...flags], io);
  return stdout();
}

function readFolder(folder) {
  return Object.fromEntries(fs.readdirSync(folder).sort().map((name) => [name, fs.readFileSync(path.join(folder, name), "utf8")]));
}

test("okf export --force replaces an earlier export and leaves other files alone", async () => {
  const out = okfTmpDir();
  await okfExport(out, [], "First");
  await assert.rejects(() => okfExport(out), /is not empty\. Use --force/);

  fs.writeFileSync(path.join(out, "CLAUDE.md"), "my own rules\n");
  // Git can check files out with Windows line endings.
  const index = path.join(out, "index.md");
  fs.writeFileSync(index, fs.readFileSync(index, "utf8").replaceAll("\n", "\r\n"));
  await okfExport(out, ["--force"], "Second");

  const files = readFolder(out);
  assert.deepEqual(Object.keys(files), ["CLAUDE.md", "index.md", "log.md", "page-start-technical.md", "page-start.md"]);
  assert.equal(files["CLAUDE.md"], "my own rules\n");
  for (const name of ["index.md", "page-start.md", "page-start-technical.md"]) {
    assert.match(files[name], /Second/);
    assert.doesNotMatch(files[name], /First/);
  }
});

test("okf export --force stops before writing when a file is not its own", async () => {
  const mark = "\n<!-- written by @sleepwalkerai/cli okf export, sha256 0000 -->\n";
  const cases = {
    "a file by someone else": (file) => fs.writeFileSync(file, "# My notes\n"),
    "an empty file": (file) => fs.writeFileSync(file, ""),
    "a file with a made-up mark": (file) => fs.writeFileSync(file, `# My notes\n${mark}`),
    "an export that was edited": (file) => fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace("First", "1st")),
    "an export with lines added": (file) => fs.appendFileSync(file, "- my own note\n"),
    "a link to another file": (file, elsewhere) => {
      fs.renameSync(file, elsewhere);
      fs.symlinkSync(elsewhere, file);
    },
    "a folder": (file) => {
      fs.rmSync(file);
      fs.mkdirSync(file);
    },
  };
  for (const [name, change] of Object.entries(cases)) {
    for (const target of ["index.md", "page-start.md"]) {
      const out = okfTmpDir();
      const elsewhere = path.join(okfTmpDir(), "elsewhere.md");
      await okfExport(out, [], "First");
      change(path.join(out, target), elsewhere);
      const before = fs.existsSync(elsewhere) ? fs.readFileSync(elsewhere, "utf8") : "";

      await assert.rejects(
        () => okfExport(out, ["--force"], "Second"),
        (error) => /^Nothing was written\. /.test(error.message) && error.message.includes(` in ${out}: ${target}. `),
        name,
      );
      for (const file of fs.readdirSync(out)) {
        if (file === target) continue;
        assert.doesNotMatch(fs.readFileSync(path.join(out, file), "utf8"), /Second/, name);
      }
      if (before) assert.equal(fs.readFileSync(elsewhere, "utf8"), before, name);
    }
  }
});

test("okf export names every file it will not replace, also from an older version", async () => {
  const out = okfTmpDir();
  await okfExport(out);
  // Version 0.5 and older left no mark in their files.
  for (const name of ["index.md", "log.md"]) {
    const file = path.join(out, name);
    fs.writeFileSync(file, fs.readFileSync(file, "utf8").replace(/\n<!-- written by .*\n$/, ""));
  }
  await assert.rejects(() => okfExport(out, ["--force"]), /Not so in .+: index\.md, log\.md\. Move or delete them/);
  // Moving them away is enough.
  fs.rmSync(path.join(out, "index.md"));
  fs.rmSync(path.join(out, "log.md"));
  await okfExport(out, ["--force"]);
  assert.equal(fs.readdirSync(out).length, 4);
});

test("okf export reports an output path it cannot use", async () => {
  const file = path.join(okfTmpDir(), "file.txt");
  fs.writeFileSync(file, "x");
  await assert.rejects(() => okfExport(file, ["--force"]), /Could not open the output folder .*file\.txt \(ENOTDIR\)/);
  assert.equal(fs.readFileSync(file, "utf8"), "x");
});

// --- engine address and config file hardening ---

test("refuses an API base URL with a user name or password and never repeats it", async () => {
  for (const value of [
    "https://user:s3cret-value@engine.example.com",
    "https://s3cret-value@engine.example.com",
    "http://user:s3cret-value@localhost:8000",
  ]) {
    const { io, requests } = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test", SLEEPWALKER_API_BASE_URL: value },
    });
    await assert.rejects(
      () => runCli(["credits"], io),
      (error) => {
        assert.match(error.message, /must not contain a user name or password/);
        assert.doesNotMatch(error.message, /s3cret-value/);
        return true;
      },
    );
    assert.equal(requests.length, 0, value);

    const shown = memoryIo({ env: { SLEEPWALKER_API_BASE_URL: value } });
    await runCli(["config", "show"], shown.io).catch(() => {});
    assert.doesNotMatch(shown.stdout() + shown.stderr(), /s3cret-value/, value);
  }
});

test("refuses an API base URL with a query string or a fragment", async () => {
  for (const value of ["https://engine.example.com/?token=1", "https://engine.example.com/#part"]) {
    const { io, requests } = memoryIo({
      env: { SLEEPWALKER_API_KEY: "sw_api_live_test", SLEEPWALKER_API_BASE_URL: value },
    });
    await assert.rejects(() => runCli(["credits"], io), /must not contain a query string/);
    assert.equal(requests.length, 0, value);
  }
});

test("keeps a path prefix in the API base URL", async () => {
  const { io, requests } = memoryIo({
    env: {
      SLEEPWALKER_API_KEY: "sw_api_live_test",
      SLEEPWALKER_API_BASE_URL: "https://engine.example.com/sleepwalker/",
    },
  });
  await runCli(["credits"], io);
  assert.equal(requests.length, 1);
  const sent = new URL(requests[0].url);
  assert.equal(`${sent.origin}${sent.pathname}`, "https://engine.example.com/sleepwalker/v1/usage");
  assert.equal(validateApiBaseUrl("https://engine.example.com/sleepwalker/"), "https://engine.example.com/sleepwalker");
});

test("does not follow redirects from the engine", async () => {
  const { io, requests } = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test", SLEEPWALKER_API_BASE_URL: "https://engine.example.com" },
    responses: [{ status: 307, headers: { location: "http://elsewhere.example/v1/usage" }, body: "" }],
  });
  await assert.rejects(() => runCli(["credits"], io), /answered with a redirect \(HTTP 307\)/);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.redirect, "manual");
});

test("a config file that is not valid JSON is reported without quoting it", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-test-"));
  fs.writeFileSync(path.join(dir, "config.json"), '{"apiKey": "sw_api_live_SECRETSECRET"', "utf8");
  const { io, requests } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await assert.rejects(
    () => runCli(["credits"], io),
    (error) => {
      assert.match(error.message, /is not valid JSON/);
      assert.doesNotMatch(error.message, /SECRET/);
      return true;
    },
  );
  assert.equal(requests.length, 0);
});

test("writing the config replaces a symbolic link instead of following it", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-test-"));
  const outside = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "sleepwalker-cli-outside-")), "target.json");
  fs.writeFileSync(outside, "{}\n");
  fs.symlinkSync(outside, path.join(dir, "config.json"));
  const { io } = memoryIo({ env: { SLEEPWALKER_CONFIG_DIR: dir } });
  await runCli(["config", "set", "api-base-url", "https://engine.example.com"], io);
  assert.equal(fs.readFileSync(outside, "utf8"), "{}\n");
  const stat = fs.lstatSync(path.join(dir, "config.json"));
  assert.ok(stat.isFile());
  assert.equal(stat.mode & 0o777, 0o600);
  const stored = JSON.parse(fs.readFileSync(path.join(dir, "config.json"), "utf8"));
  assert.equal(stored.apiBaseUrl, "https://engine.example.com");
  assert.deepEqual(fs.readdirSync(dir).filter((name) => name.endsWith(".tmp")), []);
});

test("output that is cut off by another program is not an error", async () => {
  const { spawn } = await import("node:child_process");
  const { fileURLToPath } = await import("node:url");
  const bin = fileURLToPath(new URL("../bin/sleepwalker.js", import.meta.url));
  const child = spawn(process.execPath, [bin, "commands"], { stdio: ["ignore", "pipe", "pipe"] });
  child.stdout.destroy();
  let errors = "";
  child.stderr.on("data", (chunk) => {
    errors += chunk;
  });
  const code = await new Promise((resolve) => child.on("close", resolve));

  assert.equal(errors, "");
  assert.equal(code, 0);
});
