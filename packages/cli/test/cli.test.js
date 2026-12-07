import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
import test from "node:test";
import { runCli } from "../src/cli.js";
import { DEFAULT_API_BASE_URL, isLoopbackHost, validateApiBaseUrl } from "../src/config.js";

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
          const error = new Error(next.error.message || "network error");
          error.name = next.error.name || "Error";
          throw error;
        }
        return {
          ok: next.status >= 200 && next.status < 300,
          status: next.status,
          url: next.url || String(url),
          // Map matches the Headers surface the CLI relies on (get/forEach);
          // scripted entries use lowercase names, like real Headers.
          headers: new Map(Object.entries(next.headers || {})),
          text: async () => (typeof next.body === "string" ? next.body : JSON.stringify(next.body)),
        };
      },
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
  assert.match(stdout(), /sleepwalker auth key set sw_api_live_/);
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
  assert.match(stdout(), /scope error/);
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
  ["visibility", "list"],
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
  assert.match(init.stdout(), /Open your Sleepwalker console \(http:\/\/localhost:3000 by default\) and go to API\./);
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
          skipped_probe_count: 2,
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
  const dangerousContent = "## Page: Example\u001b]52;c;Y2xpcGJvYXJk\u0007\n\nUseful\u001b[2J content\r\u202E for agents.";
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
  assert.match(human.stdout(), /Preview/);
  assert.match(human.stdout(), /Useful\[2J content for agents/);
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
        freshness_score: 78,
        sufficiency_score: 82,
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

test("visibility suggest-prompts reads the engine's prompt_suggestion wrapper", async () => {
  const body = {
    prompt_suggestion: {
      url: "https://www.example.com",
      brand_name: "Acme Outdoor",
      prompts: ["What are the best waterproof hiking jackets?", "Which outdoor brands make durable tents?"],
      prompt_count: 2,
    },
  };
  const human = memoryIo({
    env: { SLEEPWALKER_API_KEY: "sw_api_live_test" },
    responses: [{ status: 200, body }],
  });
  await runCli(["visibility", "suggest-prompts", "https://www.example.com", "--brand", "Acme Outdoor"], human.io);
  assert.match(human.stdout(), /- What are the best waterproof hiking jackets\?/);
  assert.match(human.stdout(), /- Which outdoor brands make durable tents\?/);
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
      body: { detail: { error: "insufficient_credits" } },
    }],
  });
  await assert.rejects(
    () => runCli(["ci", "run", "https://example.com", "--json"], io),
    /insufficient_credits/,
  );
  assert.match(stdout(), /"error": "insufficient_credits"/);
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

  const technicalFile = fs.readFileSync(path.join(out, "landing-technical.md"), "utf8");
  assert.match(technicalFile, /\ntype: "TechnicalSnapshot"\n/);
  assert.match(technicalFile, /1\. HTTP 301 https:\/\/a\.example\/start/);
  assert.match(technicalFile, /2\. HTTP 200 https:\/\/a\.example\/landing/);
  assert.match(technicalFile, /X-Robots-Tag header: noai/);
  assert.doesNotMatch(technicalFile, /robots\.txt/);
  assert.doesNotMatch(technicalFile, /llms\.txt/);
  assert.match(technicalFile, /"@type":"WebSite"/);

  const contentFile = fs.readFileSync(path.join(out, "landing.md"), "utf8");
  assert.match(contentFile, /## See also\n- \[Technical snapshot: Start Page\]\(\/landing-technical\.md\)/);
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
  assert.deepEqual(fs.readdirSync(out).sort(), ["index.md", "log.md", "start-technical.md"]);
  const technicalOnly = fs.readFileSync(path.join(out, "start-technical.md"), "utf8");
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
  assert.equal(requests[0].options.redirect, "follow");
  const payload = JSON.parse(stdout());
  assert.equal(payload.content, true);
  assert.equal(payload.technical, false);
  assert.equal(payload.concepts, 1);
  assert.deepEqual(fs.readdirSync(out).sort(), ["index.md", "log.md", "start.md"]);
  const contentFile = fs.readFileSync(path.join(out, "start.md"), "utf8");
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
    ["index.md", "log.md", "start-technical.md", "start.md"],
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
