import readline from "node:readline";
import { readFileSync } from "node:fs";
import { Writable } from "node:stream";
import {
  CREATE_KEY_COMMAND,
  NO_KEY_HELP,
  configPath,
  getApiBaseUrlSource,
  getApiKeySource,
  maskApiKey,
  readConfig,
  validateApiBaseUrl,
  writeConfig,
} from "./config.js";
import { createApiClient, SleepwalkerApiError } from "./http.js";
import {
  flagBool,
  flagList,
  flagNumber,
  flagString,
  parseFlags,
  readLinesFromFile,
} from "./args.js";
import { printJson, printKeyValue, printList, printNextCommands, printRunSummary } from "./format.js";
import { buildBundle, defaultOutDir, writeBundle, okfUserAgent } from "./okf.js";
import { MAX_PAGE_BYTES, fetchPage } from "./page-fetch.js";
import {
  checkAnswer,
  countOf,
  formatDate,
  hasAnswers,
  oneLine,
  printContentScore,
  printResults,
  printSavedRuns,
  withMargin,
} from "./results.js";
import { createTheme, renderCommandsHelp, renderHelp, sanitizeTerminalText, styleStatus } from "./theme.js";

// Read the version from package.json so it can never drift from the published
// release. Falls back to a literal only if the file cannot be read.
const VERSION = resolveCliVersion();

function resolveCliVersion() {
  try {
    const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
    return pkg.version || "0.3.0";
  } catch {
    return "0.3.0";
  }
}
const DEFAULT_POLL_INTERVAL_MS = 5000;
const DEFAULT_MAX_WAIT_SECONDS = 900;
// A neutral page for the example commands in setup hints.
const EXAMPLE_PAGE_URL = "https://www.example.com";
const TERMINAL_RUN_STATUSES = new Set([
  "completed",
  "partially_completed",
  "failed",
  "cancelled",
]);

const SAVED_TEST_FIELDS = [
  "name", "url", "schedule", "brand", "prompt", "prompt-file", "platform", "model", "competitor", "tag",
  "language", "country", "alert-threshold", "notify", "no-notify",
];
// The options of each saved test command. Any other one is an error: with a
// mistyped --platform, for example, a new test would ask every platform.
const SAVED_TEST_OPTIONS = new Map([
  ["show", ["json"]],
  ["create", ["type", ...SAVED_TEST_FIELDS, "json"]],
  ["update", [...SAVED_TEST_FIELDS, "json"]],
  ["delete", ["yes", "json"]],
  ["run", ["json"]],
  ["results", ["run", "answer", "limit", "starting-after", "json"]],
]);

const PLATFORM_CHOICES = [
  { label: "ChatGPT", value: "openai" },
  { label: "Perplexity", value: "perplexity" },
  { label: "Grok", value: "grok" },
  { label: "Gemini", value: "gemini" },
];

// Role keywords resolve server-side to the platform's current model for that
// slot. `sleepwalker visibility models` lists concrete ids and prices.
const MODEL_CHOICES = [
  { label: "Default model (priced per platform, see `visibility models`)", value: "" },
  { label: "Latest flagship (priced per model, see `visibility models`)", value: "latest" },
  { label: "Previous generation (priced per model, see `visibility models`)", value: "prior" },
];

function makeError(message, exitCode = 1) {
  const error = new Error(message);
  error.exitCode = exitCode;
  return error;
}

function requireArg(value, message) {
  if (!value) {
    throw makeError(message);
  }
  return value;
}

function urlArg(args, flags, usage) {
  return requireArg(args[0] || flagString(flags, "url", ""), usage);
}

function splitCsvValues(values) {
  return values
    .flatMap((value) => String(value).split(","))
    .map((value) => value.trim())
    .filter(Boolean);
}

function promptsFromFlags(flags) {
  const prompts = splitCsvValues(flagList(flags, "prompt"));
  const promptFile = flagString(flags, "prompt-file", "");
  if (promptFile) {
    prompts.push(...readLinesFromFile(promptFile));
  }
  return prompts;
}

// Model choices as { platform: model }. An entry is "platform=model", or a
// bare model/keyword when exactly one platform is named. Values are catalog
// model ids or the keywords latest / prior / default; the server validates them.
function modelsByPlatform(entries, platforms) {
  const models = {};
  for (const entry of entries) {
    const eq = entry.indexOf("=");
    if (eq > 0) {
      models[entry.slice(0, eq).trim()] = entry.slice(eq + 1).trim();
    } else if (platforms.length === 1) {
      models[platforms[0]] = entry;
    } else {
      throw makeError(`Ambiguous --model ${entry}: name its platform with --model <platform>=<model>.`);
    }
  }
  return models;
}

// The values typed for an option. Saved tests refuse an option without its
// value: an update would otherwise leave that change out without a word.
function typedValues(flags, name) {
  const values = [flags[name] ?? []].flat();
  if (values.includes(true)) {
    throw makeError(`--${name} needs a value.`);
  }
  return values;
}

// Whether a flag without a value was typed. --yes=no must not count as yes.
function switchTyped(flags, name) {
  const values = [flags[name] ?? []].flat();
  if (values.some((value) => value !== true)) {
    throw makeError(`--${name} takes no value.`);
  }
  return values.length > 0;
}

// The whole number typed for an option, or undefined.
function typedNumber(flags, name) {
  const value = typedValues(flags, name).at(-1);
  if (value !== undefined && !/^[1-9]\d*$/.test(value)) {
    throw makeError(`--${name} takes a whole number from 1, for example --${name} 1.`);
  }
  return value === undefined ? undefined : Number(value);
}

function createIdempotencyKey(prefix) {
  const random = globalThis.crypto && typeof globalThis.crypto.randomUUID === "function"
    ? globalThis.crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `cli:${prefix}:${random}`;
}

function interactiveIdempotencyKey(io, prefix) {
  if (typeof io.idempotencyKeyFactory === "function") {
    return io.idempotencyKeyFactory(prefix);
  }
  return createIdempotencyKey(prefix);
}

function shortPreview(value, maxChars = 700) {
  const text = sanitizeTerminalText(value).trim();
  if (!text) {
    return "";
  }
  if (text.length <= maxChars) {
    return text;
  }
  return `${text.slice(0, maxChars).trimEnd()}\n...`;
}

function shellQuote(value) {
  const text = sanitizeTerminalText(value);
  if (!text) {
    return "''";
  }
  return `'${text.replace(/'/g, "'\\''")}'`;
}

function firstDefined(...values) {
  return values.find((value) => value !== undefined && value !== null && value !== "");
}

function hasNonZeroCreditValue(value) {
  if (value === undefined || value === null || value === "") {
    return false;
  }
  const numeric = Number(value);
  return Number.isNaN(numeric) || numeric !== 0;
}

function billingDetailRows(payload, theme) {
  const billing = payload && typeof payload.billing === "object" ? payload.billing : {};
  const released = firstDefined(payload?.released_credits, billing.released_credits);
  return [
    ["Estimated credits", firstDefined(payload?.estimated_credits, billing.estimated_credits) ? theme.info(firstDefined(payload?.estimated_credits, billing.estimated_credits)) : ""],
    ["Reserved credits", firstDefined(payload?.reserved_credits, billing.reserved_credits) ? theme.warning(firstDefined(payload?.reserved_credits, billing.reserved_credits)) : ""],
    ["Settled credits", firstDefined(payload?.settled_credits, billing.settled_credits) ? theme.accent(firstDefined(payload?.settled_credits, billing.settled_credits)) : ""],
    ["Released credits", hasNonZeroCreditValue(released) ? theme.info(released) : ""],
    ["Billing", firstDefined(payload?.billing_status, billing.status) ? styleStatus(theme, firstDefined(payload?.billing_status, billing.status)) : ""],
  ];
}

function readSetupState(io) {
  try {
    const config = readConfig(io.env);
    const keyInfo = getApiKeySource(io.env, config);
    const baseInfo = getApiBaseUrlSource(io.env, config);
    return {
      hasApiKey: Boolean(keyInfo.key),
      apiKeySource: keyInfo.source,
      apiBaseUrl: baseInfo.value,
      configPath: configPath(io.env),
      configError: "",
    };
  } catch (error) {
    // The config file is unreadable or the API base URL was refused. No
    // request is sent in that state, so no address is reported either.
    return {
      hasApiKey: false,
      apiKeySource: "missing",
      apiBaseUrl: null,
      configPath: configPath(io.env),
      configError: error && error.message ? error.message : String(error),
    };
  }
}

function isInteractiveSession(io, flags) {
  return Boolean(
    io.stdin &&
    io.stdin.isTTY &&
    io.stdout &&
    io.stdout.isTTY &&
    !flagBool(flags, "json"),
  );
}

function withRawMode(stdin, enabled) {
  if (stdin && typeof stdin.setRawMode === "function") {
    stdin.setRawMode(enabled);
  }
}

function askLine(io, question) {
  if (io.stdin && typeof io.stdin.resume === "function") {
    io.stdin.resume();
  }
  const rl = readline.createInterface({
    input: io.stdin,
    output: io.stdout,
  });
  return new Promise((resolve) => {
    rl.question(question, (answer) => {
      rl.close();
      resolve(String(answer || "").trim());
    });
  });
}

async function askRequired(io, question) {
  for (;;) {
    const value = await askLine(io, question);
    if (value) {
      return value;
    }
    io.stdout.write(`${io.theme.warning("Required.")} Please enter a value.\n`);
  }
}

// Asks for a secret without showing what is typed.
function askSecret(io, question) {
  io.stdout.write(question);
  const rl = readline.createInterface({
    input: io.stdin,
    // As a terminal, readline turns the echo off and prints the input itself.
    output: new Writable({ write: (_chunk, _encoding, done) => done() }),
    terminal: true,
  });
  return new Promise((resolve) => {
    // Ctrl+C and Ctrl+D close the question without an answer.
    rl.on("close", () => {
      io.stdout.write("\n");
      resolve("");
    });
    rl.question("", (answer) => {
      resolve(answer.trim());
      rl.close();
    });
  });
}

async function askConfirm(io, question) {
  const value = (await askLine(io, `${question} ${io.theme.muted("[y/N]")} `)).toLowerCase();
  return value === "y" || value === "yes";
}

function writeMenu(stdout, theme, title, options, selectedIndex) {
  stdout.write(`${theme.accent(title)}\n\n`);
  options.forEach((option, index) => {
    const marker = index === selectedIndex ? theme.accent("›") : " ";
    const label = index === selectedIndex ? theme.bold(option.label) : option.label;
    const detail = option.detail ? ` ${theme.muted(`- ${option.detail}`)}` : "";
    stdout.write(`${marker} ${label}${detail}\n`);
  });
  stdout.write(`\n${theme.muted("Use ↑/↓, Enter to select, q to quit.")}\n`);
}

function selectOption(io, title, options) {
  const stdin = io.stdin;
  const stdout = io.stdout;
  const theme = io.theme;
  let selectedIndex = 0;
  let rendered = false;

  return new Promise((resolve) => {
    const cleanup = (value) => {
      stdin.off("keypress", onKeypress);
      withRawMode(stdin, false);
      if (typeof stdin.pause === "function") {
        stdin.pause();
      }
      stdout.write("\u001b[?25h");
      stdout.write("\n");
      resolve(value);
    };

    const render = () => {
      if (rendered) {
        readline.moveCursor(stdout, 0, -(options.length + 4));
        readline.clearScreenDown(stdout);
      } else {
        stdout.write("\u001b[?25l");
        rendered = true;
      }
      writeMenu(stdout, theme, title, options, selectedIndex);
    };

    const onKeypress = (_chunk, key = {}) => {
      if (key.name === "up") {
        selectedIndex = (selectedIndex - 1 + options.length) % options.length;
        render();
        return;
      }
      if (key.name === "down") {
        selectedIndex = (selectedIndex + 1) % options.length;
        render();
        return;
      }
      if (key.name === "return" || key.name === "enter") {
        cleanup(options[selectedIndex]);
        return;
      }
      if (key.name === "q" || (key.ctrl && key.name === "c")) {
        cleanup(null);
      }
    };

    readline.emitKeypressEvents(stdin);
    if (typeof stdin.resume === "function") {
      stdin.resume();
    }
    stdin.on("keypress", onKeypress);
    withRawMode(stdin, true);
    render();
  });
}

function normalizeApiBaseUrl(value) {
  if (typeof value !== "string" || !value.trim()) {
    throw makeError("Usage: sleepwalker config set api-base-url <url>");
  }
  // Same check as for SLEEPWALKER_API_BASE_URL and the stored config value.
  return validateApiBaseUrl(value);
}

async function sleep(ms, io) {
  if (typeof io.sleep === "function") {
    await io.sleep(ms);
    return;
  }
  await new Promise((resolve) => setTimeout(resolve, ms));
}

function output(stdout, flags, value, humanPrinter) {
  if (flagBool(flags, "json")) {
    printJson(stdout, value);
    return;
  }
  humanPrinter(value);
}

function formatTestType(value) {
  if (value === "ai_citations") {
    return "AI Visibility";
  }
  if (value === "content_intelligence") {
    return "Content Intelligence";
  }
  return value || "Report";
}

async function pollUntilDone({
  client,
  io,
  stdout,
  flags,
  path,
  query,
  type,
  theme,
}) {
  const intervalMs = Math.max(1000, flagNumber(flags, "poll-interval-ms", DEFAULT_POLL_INTERVAL_MS));
  const maxWaitSeconds = Math.max(1, flagNumber(flags, "max-wait-seconds", DEFAULT_MAX_WAIT_SECONDS));
  const maxWaitMs = maxWaitSeconds * 1000;
  let elapsedMs = 0;
  const quiet = flagBool(flags, "quiet");
  let lastStatus = "";
  let lastPayload = null;

  for (;;) {
    if (lastPayload && elapsedMs >= maxWaitMs) {
      const id = lastPayload.run_id || lastPayload.id || "";
      const hintCommand = type === "Content Intelligence" ? "sleepwalker ci status" : "sleepwalker visibility status";
      const error = makeError(`${type} run ${id || "unknown"} is still ${lastStatus || "unknown"} after ${maxWaitSeconds}s. Check later with \`${hintCommand} ${id || "<run_id>"}\`.`);
      error.payload = {
        timed_out: true,
        run_id: id || null,
        last_status: lastStatus || null,
        last_payload: lastPayload,
      };
      throw error;
    }

    const payload = await client.get(path, { query });
    lastPayload = payload;
    const status = String(payload.status || "").toLowerCase();
    if (!quiet && status !== lastStatus && !flagBool(flags, "json")) {
      const id = payload.run_id || payload.id || "";
      stdout.write(`${theme.muted(type)} run ${theme.id(id)} is ${styleStatus(theme, status || "unknown")}\n`);
    }
    lastStatus = status;
    if (TERMINAL_RUN_STATUSES.has(status)) {
      return payload;
    }
    await sleep(intervalMs, io);
    elapsedMs += intervalMs;
  }
}

// A run with its results, and what to look at next.
function printRunResults(stdout, run, type, theme, nextCommands) {
  printRunSummary(stdout, run, type, theme);
  stdout.write("\n");
  printResults(stdout, run, theme);
  printNextCommands(stdout, nextCommands, theme);
}

async function handleConfig(args, flags, io) {
  const theme = io.theme;
  const command = args[0];
  const config = readConfig(io.env);

  if (!command || command === "show") {
    const keyInfo = getApiKeySource(io.env, config);
    const baseInfo = getApiBaseUrlSource(io.env, config);
    const payload = {
      config_path: configPath(io.env),
      api_base_url: baseInfo.value,
      api_base_url_source: baseInfo.source,
      api_key_source: keyInfo.source,
      api_key: keyInfo.key ? maskApiKey(keyInfo.key) : null,
    };
    output(io.stdout, flags, payload, (data) => {
      printKeyValue(io.stdout, [
        ["Config file", theme.id(data.config_path)],
        ["API base", `${theme.info(data.api_base_url)} ${theme.muted(`(${data.api_base_url_source})`)}`],
        ["API key", data.api_key ? `${theme.id(data.api_key)} ${theme.muted(`(${data.api_key_source})`)}` : theme.warning("not configured")],
      ], theme);
    });
    return;
  }

  if (command === "set" && args[1] === "api-base-url") {
    const apiBaseUrl = normalizeApiBaseUrl(args[2]);
    writeConfig({ ...config, apiBaseUrl }, io.env);
    io.stdout.write(`${theme.accent("Stored")} API base URL ${theme.id(apiBaseUrl)} locally.\n`);
    return;
  }

  if (command === "clear" && args[1] === "api-base-url") {
    const next = { ...config };
    delete next.apiBaseUrl;
    writeConfig(next, io.env);
    io.stdout.write(`${theme.warning("Removed")} stored API base URL override.\n`);
    return;
  }

  throw makeError("Usage: sleepwalker config show | config set api-base-url <url> | config clear api-base-url");
}

async function handleInit(flags, io) {
  const theme = io.theme;
  const state = readSetupState(io);
  const payload = {
    configured: state.hasApiKey && !state.configError,
    config_path: state.configPath,
    api_base_url: state.apiBaseUrl,
    api_key_source: state.apiKeySource,
    config_error: state.configError || null,
    next_commands: state.hasApiKey
      ? [
        "sleepwalker doctor",
        `sleepwalker reports by-url ${EXAMPLE_PAGE_URL}`,
        "sleepwalker commands",
      ]
      : [
        "sleepwalker login",
        "sleepwalker doctor",
        `sleepwalker reports by-url ${EXAMPLE_PAGE_URL}`,
      ],
  };

  output(io.stdout, flags, payload, (data) => {
    io.stdout.write(`${theme.accent("Sleepwalker CLI setup")}\n\n`);
    printKeyValue(io.stdout, [
      ["Config file", theme.id(data.config_path)],
      ["API base", data.api_base_url ? theme.info(data.api_base_url) : ""],
      ["API key", data.configured ? `${theme.accent("configured")} ${theme.muted(`(${data.api_key_source})`)}` : theme.warning("not configured")],
    ], theme);

    if (data.config_error) {
      io.stdout.write(`\n${theme.warning("Config issue")}\n${data.config_error}\n`);
    }

    io.stdout.write(`\n${theme.accent("Next steps")}\n`);
    if (data.configured) {
      io.stdout.write(`  1. ${theme.command("sleepwalker doctor")} ${theme.muted("checks the connection to your engine and your credits.")}\n`);
      io.stdout.write(`  2. ${theme.command(`sleepwalker reports by-url ${EXAMPLE_PAGE_URL}`)} ${theme.muted("runs a safe read-only check.")}\n`);
      io.stdout.write(`  3. ${theme.command("sleepwalker commands")} ${theme.muted("shows the full command reference.")}\n`);
    } else {
      io.stdout.write("  1. Get an API key. The setup of your engine printed the first one. To make another,\n");
      io.stdout.write("     run this in the Sleepwalker folder on the server:\n");
      io.stdout.write(`     ${theme.command(CREATE_KEY_COMMAND)}\n`);
      io.stdout.write(`  2. ${theme.command("sleepwalker login")} ${theme.muted("asks for the key and stores it.")}\n`);
      io.stdout.write(`  3. ${theme.command("sleepwalker doctor")} ${theme.muted("checks the connection to your engine and your credits.")}\n`);
      io.stdout.write(`  4. ${theme.command(`sleepwalker reports by-url ${EXAMPLE_PAGE_URL}`)} ${theme.muted("runs a safe read-only check.")}\n`);
    }
  });
}

async function pauseForMenu(io) {
  await askLine(io, `\n${io.theme.muted("Press Enter to return to the menu.")}`);
}

async function runMenuAction(label, io, action) {
  try {
    io.stdout.write(`\n${io.theme.accent(label)}\n`);
    await action();
  } catch (error) {
    const message = error && error.message ? error.message : String(error);
    io.stdout.write(`\n${io.theme.error("Error")} ${sanitizeTerminalText(message)}\n`);
  }
  await pauseForMenu(io);
}

async function handleInteractiveMenu(flags, io) {
  if (!isInteractiveSession(io, flags)) {
    throw makeError("Interactive menu requires a terminal. Run `sleepwalker --help` or `sleepwalker commands` instead.");
  }

  for (;;) {
    const state = readSetupState(io);
    const options = state.hasApiKey
      ? [
        { label: "Check connection", value: "doctor", detail: "address, API key, credits" },
        { label: "Show credits", value: "credits" },
        { label: "Serialize a page", value: "page_serialize", detail: "clean content for agents" },
        { label: "Run AI Visibility", value: "visibility_run", detail: "prompt + platform" },
        { label: "Score content", value: "ci_score", detail: "quick Content Intelligence" },
        { label: "Run Content Intelligence", value: "ci_run", detail: "saved run" },
        { label: "Find reports by URL", value: "reports_by_url" },
        { label: "Command reference", value: "commands" },
        { label: "Clear stored API key", value: "clear_key" },
        { label: "Exit", value: "exit" },
      ]
      : [
        { label: "Enter API key", value: "set_key", detail: "paste sw_api_live_..." },
        { label: "Setup checklist", value: "init", detail: "where to get a key" },
        { label: "Command reference", value: "commands" },
        { label: "Exit", value: "exit" },
      ];

    const selected = await selectOption(io, "Sleepwalker CLI", options);
    if (!selected || selected.value === "exit") {
      io.stdout.write(`${io.theme.muted("Bye.")}\n`);
      return;
    }

    if (selected.value === "set_key") {
      await runMenuAction("Store API key", io, async () => handleAuth(["login"], {}, io));
      continue;
    }

    if (selected.value === "init") {
      await runMenuAction("Setup checklist", io, async () => handleInit({}, io));
      continue;
    }

    if (selected.value === "commands") {
      await runMenuAction("Command reference", io, async () => {
        io.stdout.write(renderCommandsHelp(io.theme));
      });
      continue;
    }

    if (selected.value === "clear_key") {
      await runMenuAction("Clear stored API key", io, async () => handleAuth(["key", "clear"], {}, io));
      continue;
    }

    if (selected.value === "doctor") {
      await runMenuAction("Connection check", io, async () => handleDoctor({}, io));
      continue;
    }

    if (selected.value === "credits") {
      await runMenuAction("Credits", io, async () => handleUsage({}, io));
      continue;
    }

    if (selected.value === "page_serialize") {
      await runMenuAction("Page serialization", io, async () => {
        const url = await askRequired(io, "URL: ");
        await handlePage(["serialize", url], {}, io);
      });
      continue;
    }

    if (selected.value === "visibility_run") {
      await runMenuAction("AI Visibility run", io, async () => {
        const url = await askRequired(io, "URL: ");
        const brand = await askRequired(io, "Brand / target entity: ");
        const prompt = await askRequired(io, "Prompt: ");
        const platform = await selectOption(io, "Choose platform", PLATFORM_CHOICES);
        if (!platform) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        const model = await selectOption(io, "Choose model", MODEL_CHOICES);
        if (!model) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        const watch = await askConfirm(io, "Watch until the run finishes?");
        const confirmed = await askConfirm(io, "Queue this run now? It can use credits.");
        if (!confirmed) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        const runFlags = {
          brand,
          prompt,
          platform: platform.value,
          watch,
          "idempotency-key": interactiveIdempotencyKey(io, "visibility-run"),
        };
        if (model.value) {
          runFlags.model = model.value;
        }
        await handleVisibility(["run", url], runFlags, io);
      });
      continue;
    }

    if (selected.value === "ci_score") {
      await runMenuAction("Content score", io, async () => {
        const url = await askRequired(io, "URL: ");
        const confirmed = await askConfirm(io, "Score this page now? It can use credits.");
        if (!confirmed) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        await handleCi(["score", url], {}, io);
      });
      continue;
    }

    if (selected.value === "ci_run") {
      await runMenuAction("Content Intelligence run", io, async () => {
        const url = await askRequired(io, "URL: ");
        const depth = await selectOption(io, "Choose analysis depth", [
          { label: "Full", value: "full", detail: "saved run with recommendations" },
          { label: "Score", value: "score", detail: "lighter saved run" },
        ]);
        if (!depth) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        const watch = await askConfirm(io, "Watch until the run finishes?");
        const confirmed = await askConfirm(io, "Queue this run now? It can use credits.");
        if (!confirmed) {
          io.stdout.write(`${io.theme.warning("Cancelled.")}\n`);
          return;
        }
        await handleCi(["run", url], {
          depth: depth.value,
          watch,
          "idempotency-key": interactiveIdempotencyKey(io, "content-run"),
        }, io);
      });
      continue;
    }

    if (selected.value === "reports_by_url") {
      await runMenuAction("Reports by URL", io, async () => {
        const url = await askRequired(io, "URL: ");
        await handleReports(["by-url", url], {}, io);
      });
    }
  }
}

async function handleDoctor(flags, io) {
  const theme = io.theme;
  const config = readConfig(io.env);
  const keyInfo = getApiKeySource(io.env, config);
  // A refused API base URL is reported as a failed check. No client is
  // created for it, so the connection check sends nothing.
  let baseInfo;
  try {
    baseInfo = { ...getApiBaseUrlSource(io.env, config), error: "" };
  } catch (error) {
    if (!error || error.code !== "invalid_api_base_url") {
      throw error;
    }
    baseInfo = { source: error.source, value: null, error: error.message };
  }
  const client = baseInfo.error ? null : createApiClient({ env: io.env, fetchImpl: io.fetch });
  const checks = [
    {
      name: "API base",
      status: baseInfo.error ? "error" : "ok",
      detail: baseInfo.error || `${baseInfo.value} (${baseInfo.source})`,
    },
    {
      name: "API key",
      status: keyInfo.key ? "ok" : "missing",
      detail: keyInfo.key ? `${maskApiKey(keyInfo.key)} (${keyInfo.source})` : NO_KEY_HELP,
    },
  ];
  let usage = null;

  if (client && keyInfo.key) {
    try {
      usage = await client.get("/v1/usage", { query: { recent_limit: 1 } });
      checks.push({
        name: "API reachability",
        status: "ok",
        detail: "authenticated",
      });
    } catch (error) {
      checks.push({
        name: "API reachability",
        status: "error",
        detail: error instanceof SleepwalkerApiError ? `${error.status || "HTTP"} ${error.message}` : error.message,
      });
    }
  }

  const ready = checks.every((check) => check.status === "ok");
  const credits = usage && usage.credits ? usage.credits : {};
  const payload = {
    ready,
    api_base_url: baseInfo.value,
    api_base_url_source: baseInfo.source,
    api_key_source: keyInfo.source,
    api_key: keyInfo.key ? maskApiKey(keyInfo.key) : null,
    credits: usage ? credits : null,
    checks,
  };

  output(io.stdout, flags, payload, (data) => {
    io.stdout.write(`${data.ready ? theme.accent("Sleepwalker CLI is ready.") : theme.warning("Sleepwalker CLI needs attention.")}\n\n`);
    printList(io.stdout, data.checks, (check) => {
      const marker = check.status === "ok" ? theme.accent("ok") : theme.warning(check.status);
      return `${marker}  ${check.name}: ${sanitizeTerminalText(check.detail)}`;
    });
    if (data.credits) {
      io.stdout.write("\n");
      printKeyValue(io.stdout, [
        ["Available credits", theme.accent(data.credits.available_credit_units || "0.00")],
        ["Used credits", theme.info(data.credits.used_credit_units || "0.00")],
      ], theme);
    }
    if (data.ready) {
      printNextCommands(io.stdout, [
        `sleepwalker reports by-url ${EXAMPLE_PAGE_URL}`,
        "sleepwalker commands",
      ], theme);
      io.stdout.write(`\n${theme.muted("If an action fails because this key is not allowed to run it, make a new key on the server:")}\n`);
      io.stdout.write(`  ${theme.command(CREATE_KEY_COMMAND)}\n`);
    }
  });

  if (!ready) {
    throw makeError("Sleepwalker CLI doctor found setup issues.");
  }
}

async function handleAuth(args, flags, io) {
  const theme = io.theme;
  const subcommand = args[0];
  const nested = args[1];
  if (subcommand === "key" && nested === "set") {
    const key = requireArg(args[2], "Usage: sleepwalker auth key set <api_key>");
    const config = readConfig(io.env);
    writeConfig({ ...config, apiKey: key }, io.env);
    io.stdout.write(`${theme.accent("Stored")} API key ${theme.id(maskApiKey(key))} locally.\n`);
    return;
  }
  if (subcommand === "key" && nested === "show") {
    const config = readConfig(io.env);
    const envKey = io.env.SLEEPWALKER_API_KEY;
    const key = envKey || config.apiKey || "";
    if (!key) {
      io.stdout.write(`No API key configured. ${NO_KEY_HELP}\n`);
      return;
    }
    io.stdout.write(`${theme.id(maskApiKey(key))}${theme.muted(envKey ? " (from env)" : " (from config)")}\n`);
    return;
  }
  if (subcommand === "key" && nested === "clear") {
    const config = readConfig(io.env);
    const next = { ...config };
    delete next.apiKey;
    writeConfig(next, io.env);
    io.stdout.write(`${theme.warning("Removed")} stored API key from local config.\n`);
    return;
  }
  if (subcommand === "login") {
    io.stdout.write("The CLI needs an API key. The setup of your engine printed the first one. To make another,\n");
    io.stdout.write("run this in the Sleepwalker folder on the server:\n\n");
    io.stdout.write(`  ${theme.command(CREATE_KEY_COMMAND)}\n\n`);
    if (!isInteractiveSession(io, flags)) {
      io.stdout.write(`Then run this in a terminal, where it can ask for the key:\n\n  ${theme.command("sleepwalker login")}\n\n`);
      io.stdout.write("In a script, set SLEEPWALKER_API_KEY instead.\n");
      return;
    }
    const key = await askSecret(io, "Paste the API key (it is not shown): ");
    await handleAuth(["key", "set", requireArg(key, "No API key was entered.")], {}, io);
    io.stdout.write("\n");
    await handleDoctor({}, io);
    return;
  }
  if (subcommand === "whoami") {
    const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
    const payload = await client.get("/v1/usage", { query: { recent_limit: 5 } });
    output(io.stdout, flags, payload, (data) => {
      const credits = data.credits || {};
      printKeyValue(io.stdout, [
        ["Account", sanitizeTerminalText(data.email || data.user_email || data.user_id || "authenticated")],
        ["Available credits", theme.accent(credits.available_credit_units || "0.00")],
        ["Used credits", theme.info(credits.used_credit_units || "0.00")],
        ["API base", theme.id(client.baseUrl)],
      ], theme);
    });
    return;
  }
  throw makeError("Unknown auth command. Run `sleepwalker --help`.");
}

async function handleReports(args, flags, io) {
  const theme = io.theme;
  if (args[0] !== "by-url") {
    throw makeError("Usage: sleepwalker reports by-url <url> [--type ai_citations|content_intelligence] [--days 90] [--limit 5]");
  }
  const url = urlArg(args.slice(1), flags, "Usage: sleepwalker reports by-url <url>");
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const payload = await client.get("/v1/reports/by-url", {
    query: {
      url,
      test_type: flagString(flags, "type", flagString(flags, "test-type", "")),
      days: flagNumber(flags, "days", 90),
      limit: flagNumber(flags, "limit", 5),
    },
  });

  output(io.stdout, flags, payload, (data) => {
    printKeyValue(io.stdout, [
      ["URL", theme.info(data.url || url)],
      ["Matches", data.match_count ?? (data.matches || []).length],
      ["Lookback", `${data.days || 90} days`],
    ], theme);
    if (data.matches && data.matches.length) {
      io.stdout.write("\n");
      printList(io.stdout, data.matches, (match) => {
        const test = match.test || {};
        const runs = match.runs || [];
        const latest = runs[0] || {};
        const result = latest.overall_band || latest.status || "no runs";
        return `${theme.id(test.id || "")}  ${theme.muted(formatTestType(test.test_type))}  ${oneLine(test.name || "Untitled")}  ${theme.info(test.url || "")}  ${styleStatus(theme, result)}`;
      });
    }
  });
}

async function handleUsage(flags, io) {
  const theme = io.theme;
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const payload = await client.get("/v1/usage", {
    query: { recent_limit: flagNumber(flags, "recent-limit", 20) },
  });
  output(io.stdout, flags, payload, (data) => {
    const credits = data.credits || {};
    printKeyValue(io.stdout, [
      ["Available credits", theme.accent(credits.available_credit_units || "0.00")],
      ["Used credits", theme.info(credits.used_credit_units || "0.00")],
      ["Active grants", credits.active_grant_count ?? 0],
    ], theme);
  });
}

async function handleActivity(args, flags, io) {
  const theme = io.theme;
  if (args[0] !== "list") {
    throw makeError("Usage: sleepwalker activity list [--limit 10] [--kind all]");
  }
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const kind = flagString(flags, "kind", "all");
  const payload = await client.get("/v1/activity", {
    query: {
      limit: flagNumber(flags, "limit", 10),
      kind,
    },
  });
  output(io.stdout, flags, payload, (data) => {
    printList(io.stdout, data.items || [], (item) => {
      const credits = item.credits || item.estimated_credits;
      return [
        theme.muted(item.created_at || ""),
        theme.info(item.source || "unknown"),
        sanitizeTerminalText(item.action || item.kind || "request"),
        styleStatus(theme, item.status || "unknown"),
        credits && theme.warning(`${credits} credits`),
        item.run_id && theme.id(item.run_id),
        item.url && theme.info(item.url),
      ].filter(Boolean).join("  ");
    }, kind === "all" ? "No runs yet." : "No runs of this kind yet.");
  });
}

// The fields of a saved test that were typed as options, under their API
// names. The engine checks the values.
function savedTestFields(flags) {
  const fields = {};
  for (const [option, field] of [
    ["name", "name"],
    ["url", "url"],
    ["schedule", "schedule"],
    ["brand", "brand_name"],
    ["language", "language"],
    ["country", "country"],
  ]) {
    const value = typedValues(flags, option).at(-1);
    if (value !== undefined) {
      fields[field] = requireArg(value.trim(), `--${option} needs a value.`);
    }
  }
  if (fields.schedule === "none") {
    fields.schedule = null;
  }

  if ([...typedValues(flags, "prompt"), ...typedValues(flags, "prompt-file")].length) {
    fields.prompts = promptsFromFlags(flags);
  }
  const platforms = splitCsvValues(typedValues(flags, "platform"));
  if (flags.platform !== undefined) {
    requireArg(platforms.length, "--platform needs a value.");
    fields.platforms = platforms;
  }
  // An empty value clears these three.
  if (flags.model !== undefined) {
    fields.models = modelsByPlatform(splitCsvValues(typedValues(flags, "model")), platforms);
  }
  if (flags.competitor !== undefined) {
    fields.competitors = splitCsvValues(typedValues(flags, "competitor"));
  }
  if (flags.tag !== undefined) {
    fields.tags = splitCsvValues(typedValues(flags, "tag"));
  }

  const threshold = typedValues(flags, "alert-threshold").at(-1);
  if (threshold !== undefined) {
    if (threshold !== "none" && !/^\d+$/.test(threshold)) {
      throw makeError("--alert-threshold takes a whole number from 1 to 100, or none.");
    }
    fields.alert_threshold = threshold === "none" ? null : Number(threshold);
  }
  const notify = switchTyped(flags, "notify");
  const noNotify = switchTyped(flags, "no-notify");
  if (notify && noNotify) {
    throw makeError("Use --notify or --no-notify, not both.");
  }
  if (notify || noNotify) {
    fields.notify = notify;
  }
  return fields;
}

function alertText(test) {
  const threshold = test.alert_threshold;
  if (!threshold) {
    return "off (no threshold)";
  }
  if (test.notify === false) {
    return `off (threshold ${threshold})`;
  }
  return test.test_type === "content_intelligence"
    ? `when the score is below ${threshold}`
    : `when the mention rate falls by ${threshold} points or more`;
}

function printSavedTest(stdout, test, theme) {
  const text = (value) => oneLine([value ?? []].flat().join(", "));
  printKeyValue(stdout, [
    ["Test ID", theme.id(test.id)],
    ["Name", text(test.name)],
    ["Type", text(formatTestType(test.test_type))],
    ["URL", theme.info(test.url)],
    ["Schedule", text(test.schedule) || "none"],
    ["Status", styleStatus(theme, test.status)],
    ["Last run", text(test.last_run) || "never"],
    ["Brand", text(test.brand_name)],
    ["Platforms", text(test.platforms)],
    ["Models", text(Object.entries(test.models || {}).map(([platform, model]) => `${platform}=${model}`))],
    ["Competitors", text(test.competitors)],
    ["Tags", text(test.tags)],
    ["Language", text(test.language)],
    ["Country", text(test.country)],
    ["Alert email", alertText(test)],
  ], theme);
  if (test.prompts?.length) {
    stdout.write(`\n${theme.accent("Prompts")}\n`);
    printList(stdout, test.prompts, (prompt) => `${theme.accent("-")} ${oneLine(prompt)}`);
  }
}

async function handleTests(args, flags, io) {
  const theme = io.theme;
  const command = args[0];
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });

  if (command === "list") {
    const payload = await client.get("/v1/tests", {
      query: {
        limit: flagNumber(flags, "limit", 20),
        test_type: flagString(flags, "type", ""),
        brand_name: flagString(flags, "brand", ""),
        starting_after: flagString(flags, "starting-after", ""),
      },
    });
    output(io.stdout, flags, payload, (data) => {
      printList(io.stdout, data.tests || [], (test) => {
        return `${theme.id(test.id)}  ${theme.muted(test.test_type)}  ${sanitizeTerminalText(test.schedule || "no schedule")}  ${oneLine(test.name || "Untitled")}  ${theme.info(test.url)}`;
      });
      if (data.has_more) {
        const filters = ["limit", "type", "brand"]
          .filter((name) => flagString(flags, name))
          .map((name) => `--${name} ${shellQuote(flagString(flags, name))}`);
        printNextCommands(io.stdout, [
          ["sleepwalker tests list", ...filters, `--starting-after ${shellQuote(data.next_starting_after)}`].join(" "),
        ], theme);
      }
    });
    return;
  }

  const options = SAVED_TEST_OPTIONS.get(command);
  if (!options) {
    throw makeError("Usage: sleepwalker tests list | show <test_id> | results <test_id> | create | update <test_id> | delete <test_id> | run <test_id>. Run `sleepwalker commands` for the options.");
  }
  const unknown = Object.keys(flags).find((name) => !options.includes(name));
  if (unknown) {
    throw makeError(`Unknown option for tests ${command}: --${unknown}. Run \`sleepwalker commands\` for the options.`);
  }
  const [testId, extra] = command === "create" ? ["", args[1]] : args.slice(1);
  if (extra !== undefined) {
    throw makeError(`Unexpected argument: ${extra}. Give each value after its option, in quotes when it contains spaces.`);
  }

  if (command === "create") {
    const testType = requireArg(flagString(flags, "type"), "Missing --type ai_citations or --type content_intelligence.");
    const fields = savedTestFields(flags);
    requireArg(fields.name, "Missing --name <name>.");
    requireArg(fields.url, "Missing --url <url>.");
    if (testType === "ai_citations") {
      requireArg(fields.brand_name, "Missing --brand <brand>.");
      requireArg(fields.prompts?.length, "Missing --prompt <prompt> or --prompt-file <path>.");
    }
    const payload = await client.post("/v1/tests", { test_type: testType, ...fields });
    output(io.stdout, flags, payload, ({ test }) => {
      io.stdout.write(`${theme.accent("Saved test created")}\n\n`);
      printSavedTest(io.stdout, test, theme);
      printNextCommands(io.stdout, [
        `sleepwalker tests run ${shellQuote(test.id)}`,
        `sleepwalker tests show ${shellQuote(test.id)}`,
      ], theme);
    });
    return;
  }

  requireArg(testId, `Usage: sleepwalker tests ${command} <test_id>. \`sleepwalker tests list\` prints the IDs.`);
  const testPath = `/v1/tests/${encodeURIComponent(testId)}`;

  if (command === "show") {
    const payload = await client.get(testPath);
    output(io.stdout, flags, payload, ({ test }) => {
      printSavedTest(io.stdout, test, theme);
      printNextCommands(io.stdout, [
        `sleepwalker tests results ${shellQuote(testId)}`,
        `sleepwalker tests run ${shellQuote(testId)}`,
      ], theme);
    });
    return;
  }

  if (command === "results") {
    await handleSavedTestResults(testId, testPath, client, flags, io);
    return;
  }

  if (command === "update") {
    const fields = savedTestFields(flags);
    requireArg(Object.keys(fields).length, "Nothing to change. Name at least one option, for example --schedule weekly.");
    const payload = await client.patch(testPath, fields);
    output(io.stdout, flags, payload, ({ test }) => {
      io.stdout.write(`${theme.accent("Saved test updated")}\n\n`);
      printSavedTest(io.stdout, test, theme);
    });
    return;
  }

  if (command === "delete") {
    if (!switchTyped(flags, "yes")) {
      if (!isInteractiveSession(io, flags)) {
        throw makeError("Nothing was deleted. Add --yes to delete the saved test with all its runs and results. This cannot be undone.");
      }
      const { test } = await client.get(testPath);
      const confirmed = await askConfirm(
        io,
        `Delete the saved test "${oneLine(test.name)}" with all its runs and results? This cannot be undone.`,
      );
      if (!confirmed) {
        io.stdout.write(`${theme.warning("Cancelled.")} Nothing was deleted.\n`);
        return;
      }
    }
    const payload = await client.delete(testPath);
    output(io.stdout, flags, payload, (data) => {
      io.stdout.write(`${theme.warning("Deleted")} saved test ${theme.id(data.test_id)} with all its runs and results.\n`);
    });
    return;
  }

  if (command === "run") {
    if (!flagBool(flags, "json")) {
      io.stdout.write(`${theme.muted("Running the saved test. This can take several minutes.")}\n\n`);
    }
    let payload;
    try {
      payload = await client.post(`${testPath}/run`);
    } catch (error) {
      // Node waits 5 minutes for an answer. The engine does not stop then: it
      // finishes the run and stores the result.
      if (error?.cause?.code !== "UND_ERR_HEADERS_TIMEOUT") {
        throw error;
      }
      const timeout = makeError(`The run takes longer than 5 minutes, so the CLI stopped waiting. It goes on in the engine. Read the results later with \`sleepwalker tests results ${testId}\`.`);
      timeout.payload = { timed_out: true, test_id: testId };
      throw timeout;
    }
    output(io.stdout, flags, payload, (data) => {
      printKeyValue(io.stdout, [
        ["Type", sanitizeTerminalText(formatTestType(data.test_type))],
        ["Run ID", data.run_id ? theme.id(data.run_id) : ""],
        ["Status", styleStatus(theme, data.status)],
        ["URL", theme.info(data.url)],
        ...billingDetailRows(data, theme),
      ], theme);
      io.stdout.write("\n");
      printResults(io.stdout, data, theme);
      printNextCommands(io.stdout, [
        savedAnswerCommand(testId, data),
        `sleepwalker tests results ${shellQuote(testId)}`,
      ], theme);
    });
  }
}

function savedAnswerCommand(testId, run) {
  return run.run_id && hasAnswers(run)
    ? `sleepwalker tests results ${shellQuote(testId)} --run ${shellQuote(run.run_id)} --answer 1`
    : "";
}

// Lists the recent runs of a saved test and prints the results of the newest
// one that has any. With --run it prints that run only.
async function handleSavedTestResults(testId, testPath, client, flags, io) {
  const theme = io.theme;
  const answer = typedNumber(flags, "answer");
  const limit = typedNumber(flags, "limit");
  const startingAfter = typedValues(flags, "starting-after").at(-1);
  let runId = typedValues(flags, "run").at(-1);
  let nextPage = "";

  if (runId === undefined) {
    const payload = await client.get(`${testPath}/runs`, { query: { limit, starting_after: startingAfter } });
    if (flagBool(flags, "json")) {
      printJson(io.stdout, payload);
      return;
    }
    if (!payload.runs.length) {
      io.stdout.write(`${startingAfter ? "There are no earlier runs." : "This saved test has not run yet."}\n`);
      printNextCommands(io.stdout, [`sleepwalker tests run ${shellQuote(testId)}`], theme);
      return;
    }
    if (answer === undefined) {
      io.stdout.write(`${theme.accent(`Runs of ${oneLine(payload.test?.name)}`)}\n`);
      printSavedRuns(io.stdout, payload.runs, theme);
      io.stdout.write("\n");
    }
    if (payload.has_more) {
      nextPage = [
        `sleepwalker tests results ${shellQuote(testId)}`,
        limit ? `--limit ${limit}` : "",
        `--starting-after ${shellQuote(payload.next_starting_after)}`,
      ].filter(Boolean).join(" ");
    }
    // A run that waits in the queue counts as one with a result, but has none.
    runId = payload.runs.find((run) => run.has_full_result && run.status !== "running")?.run_id;
    if (runId === undefined) {
      io.stdout.write("None of these runs has results.\n");
      printNextCommands(io.stdout, [nextPage], theme);
      return;
    }
  }

  requireArg(runId, "--run needs a value.");
  const payload = await client.get(`${testPath}/runs/${encodeURIComponent(runId)}`);
  checkAnswer(payload.run, answer);
  output(io.stdout, flags, payload, ({ run }) => {
    printKeyValue(io.stdout, [
      ["Run ID", theme.id(run.run_id)],
      ["Date", formatDate(run.created_at)],
      ["Status", styleStatus(theme, run.status)],
      ["URL", theme.info(run.url)],
    ], theme);
    io.stdout.write("\n");
    printResults(io.stdout, run, theme, answer);
    printNextCommands(io.stdout, answer === undefined ? [savedAnswerCommand(testId, run), nextPage] : [], theme);
  });
}

async function handlePage(args, flags, io) {
  const theme = io.theme;
  if (args[0] !== "serialize") {
    throw makeError("Usage: sleepwalker page serialize <url>");
  }
  const url = urlArg(args.slice(1), flags, "Usage: sleepwalker page serialize <url>");
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const payload = await client.post("/v1/pages/content/serialize", {
    url,
    extraction_mode: flagString(flags, "mode", flagString(flags, "extraction-mode", "")) || undefined,
    max_chars: flagNumber(flags, "max-chars", undefined),
    offset: flagNumber(flags, "offset", undefined),
  });
  output(io.stdout, flags, payload, (data) => {
    const serialization = data.serialization || data;
    if (serialization.blocked || serialization.serialization_issue || data.blocked || data.serialization_issue) {
      io.stdout.write(`${sanitizeTerminalText(serialization.blocked_message || serialization.issue_message || data.blocked_message || data.issue_message || "Page could not be serialized.")}\n`);
      return;
    }
    const contentView = serialization.content_view || "";
    io.stdout.write(`${theme.accent("Page serialized")}\n\n`);
    printKeyValue(io.stdout, [
      ["URL", theme.info(serialization.url || url)],
      ["HTTP status", serialization.http_status ? styleStatus(theme, serialization.http_status) : ""],
      ["Content", `${serialization.content_view_chars ?? contentView.length} chars${serialization.content_view_truncated ? " (truncated)" : ""}`],
      ...billingDetailRows(serialization, theme),
    ], theme);
    const preview = shortPreview(contentView);
    if (preview) {
      io.stdout.write(`\n${theme.accent("Preview")}\n${withMargin(preview)}\n`);
    }
    printNextCommands(io.stdout, [
      `sleepwalker page serialize ${shellQuote(serialization.url || url)} --json`,
      `sleepwalker reports by-url ${shellQuote(serialization.url || url)}`,
    ], theme);
  });
}

async function handleVisibility(args, flags, io) {
  const theme = io.theme;
  const command = args[0];
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const type = theme.accent("AI Visibility");
  const statusCommand = (run) => `sleepwalker visibility status ${shellQuote(run.run_id)}`;
  const printVisibilitySummary = (run) => printRunSummary(io.stdout, run, type, theme, {
    nextCommands: [`${statusCommand(run)} --results`],
  });
  const printVisibilityResults = (run) => printRunResults(io.stdout, run, type, theme, [
    hasAnswers(run) ? `${statusCommand(run)} --answer 1` : "",
  ]);

  if (command === "suggest-prompts") {
    const url = urlArg(args.slice(1), flags, "Usage: sleepwalker visibility suggest-prompts <url> --brand <brand>");
    const brand = requireArg(flagString(flags, "brand", ""), "Missing --brand <brand>.");
    const payload = await client.post("/v1/visibility/prompts/suggest", {
      url,
      brand_name: brand,
      language: flagString(flags, "language") || undefined,
      country: flagString(flags, "country") || undefined,
    });
    output(io.stdout, flags, payload, (response) => {
      // The engine wraps the result in `prompt_suggestion`.
      const data = response.prompt_suggestion || response;
      if (data.prompt_generation_issue || data.blocked || data.site_error) {
        io.stdout.write(`${oneLine(data.issue_message || data.blocked_message || data.site_error_message) || "No prompts could be suggested for this page."}\n`);
        return;
      }
      const prompts = (data.prompts || []).map((prompt) => oneLine(prompt));
      printList(io.stdout, prompts, (prompt) => `${theme.accent("-")} ${prompt}`);
      if (prompts.length) {
        printNextCommands(io.stdout, [
          `sleepwalker visibility run ${shellQuote(url)} --brand ${shellQuote(brand)} --prompt ${shellQuote(prompts[0])} --platform perplexity`,
        ], theme);
      }
    });
    return;
  }

  if (command === "models") {
    const payload = await client.get("/v1/visibility/models");
    output(io.stdout, flags, payload, (data) => {
      const platforms = data.platforms || {};
      const roles = data.roles || {};
      for (const [platform, options] of Object.entries(platforms)) {
        io.stdout.write(`${theme.accent(platform)}\n`);
        for (const option of options || []) {
          const marker = option.default ? theme.info(" (default)") : "";
          io.stdout.write(
            `  ${theme.id(option.id)}${marker}  ${theme.muted(`${option.tier}, ${option.credits_per_probe} cr/probe`)}\n`,
          );
        }
        const role = roles[platform];
        if (role) {
          io.stdout.write(`  ${theme.muted(`roles: latest=${role.latest} prior=${role.prior}`)}\n`);
        }
      }
      printNextCommands(io.stdout, [
        'sleepwalker visibility run <url> --brand <brand> --prompt <prompt> --platform openai --model latest',
      ], theme);
    });
    return;
  }

  if (command === "run") {
    const url = urlArg(args.slice(1), flags, "Usage: sleepwalker visibility run <url> --brand <brand> --prompt <prompt> --platform <platform> [--model <platform=model>]");
    const prompts = promptsFromFlags(flags);
    const platforms = splitCsvValues(flagList(flags, "platform"));
    if (!prompts.length) {
      throw makeError("Missing --prompt <prompt> or --prompt-file <path>.");
    }
    if (!platforms.length) {
      throw makeError("Missing --platform <platform>.");
    }
    const models = modelsByPlatform(splitCsvValues(flagList(flags, "model")), platforms);
    const payload = await client.post("/v1/visibility/runs", {
      url,
      target_entity: requireArg(flagString(flags, "brand", flagString(flags, "target", "")), "Missing --brand <brand>."),
      prompts,
      platforms,
      models: Object.keys(models).length ? models : undefined,
      competitors: splitCsvValues(flagList(flags, "competitor")),
      language: flagString(flags, "language", "en"),
      country: flagString(flags, "country", "US"),
      idempotency_key: flagString(flags, "idempotency-key") || undefined,
    });
    if (flagBool(flags, "watch")) {
      const watched = await pollUntilDone({
        client,
        io,
        stdout: io.stdout,
        flags,
        path: `/v1/visibility/runs/${payload.run_id}`,
        query: { include_probes: true, include_results: true },
        type: "Visibility",
        theme,
      });
      output(io.stdout, flags, watched, (data) => printVisibilityResults({
        // Only the first answer says why questions were skipped.
        skipped_probe_count: payload.skipped_probe_count,
        skipped_reason: payload.skipped_reason,
        ...data,
      }));
    } else {
      output(io.stdout, flags, payload, printVisibilitySummary);
    }
    return;
  }

  if (command === "status") {
    const runId = requireArg(args[1], "Usage: sleepwalker visibility status <run_id> [--results] [--answer <n>]");
    const answer = typedNumber(flags, "answer");
    const withResults = flagBool(flags, "results") || answer !== undefined;
    const payload = await client.get(`/v1/visibility/runs/${encodeURIComponent(runId)}`, {
      query: {
        include_probes: flagBool(flags, "probes") || withResults,
        include_results: withResults,
      },
    });
    checkAnswer(payload, answer);
    output(io.stdout, flags, payload, (data) => {
      if (answer !== undefined) {
        printResults(io.stdout, data, theme, answer);
      } else if (withResults) {
        printVisibilityResults(data);
      } else {
        printVisibilitySummary(data);
      }
    });
    return;
  }

  if (command === "cancel") {
    const runId = requireArg(args[1], "Usage: sleepwalker visibility cancel <run_id>");
    const payload = await client.post(`/v1/visibility/runs/${encodeURIComponent(runId)}/cancel`);
    output(io.stdout, flags, payload, (data) => {
      if (data.already_terminal) {
        io.stdout.write("This run had already ended. Nothing changed.\n\n");
      }
      printKeyValue(io.stdout, [
        ["Run ID", theme.id(data.run_id)],
        ["Status", styleStatus(theme, data.status)],
        ["Cancelled now", countOf(data.cancelled_now, "waiting question")],
        ["Still running", data.running_probe_count ? countOf(data.running_probe_count, "question") : ""],
        ["Settled credits", theme.accent(data.settled_credits)],
        ["Released credits", theme.info(data.released_credits)],
      ], theme);
      if (data.billing_pending) {
        io.stdout.write("\nA question that is already running finishes and uses its credits. The rest of the reserved credits is released after that.\n");
      }
      printNextCommands(io.stdout, [`sleepwalker visibility status ${shellQuote(data.run_id)} --results`], theme);
    });
    return;
  }

  if (command === "list") {
    const payload = await client.get("/v1/visibility/runs", {
      query: {
        limit: flagNumber(flags, "limit", 20),
        status: flagString(flags, "status", ""),
        starting_after: flagString(flags, "starting-after", ""),
      },
    });
    output(io.stdout, flags, payload, (data) => {
      printList(io.stdout, data.runs || [], (run) => `${theme.id(run.run_id || run.id)}  ${styleStatus(theme, run.status)}  ${theme.info(run.url || "")}`);
    });
    return;
  }

  throw makeError("Unknown visibility command. Run `sleepwalker --help`.");
}

async function handleCi(args, flags, io) {
  const theme = io.theme;
  const command = args[0];
  const client = createApiClient({ env: io.env, fetchImpl: io.fetch });
  const type = theme.ci("Content Intelligence");
  const resultCommand = (run) => `sleepwalker ci status ${shellQuote(run.run_id)} --result`;
  const printContentSummary = (run) => printRunSummary(io.stdout, run, type, theme, {
    nextCommands: [resultCommand(run)],
  });
  const printContentResults = (run) => printRunResults(io.stdout, run, type, theme, [`${resultCommand(run)} --json`]);

  if (command === "score") {
    const url = urlArg(args.slice(1), flags, "Usage: sleepwalker ci score <url>");
    const payload = await client.post("/v1/content-intelligence/content/score", {
      url,
      extraction_mode: flagString(flags, "mode", flagString(flags, "extraction-mode", "")) || undefined,
      industry: flagString(flags, "industry") || undefined,
      language: flagString(flags, "language") || undefined,
      country: flagString(flags, "country") || undefined,
    });
    output(io.stdout, flags, payload, (response) => {
      // The engine wraps the result in `content_score`.
      const data = response.content_score || response;
      if (data.content_score_issue || data.blocked || data.site_error) {
        io.stdout.write(`${sanitizeTerminalText(data.issue_message || data.blocked_message || data.site_error_message || "Content could not be scored.")}\n`);
        return;
      }
      io.stdout.write(`${theme.ci("Content score")}\n\n`);
      printContentScore(io.stdout, data, theme, [
        ["Trend source", oneLine(data.trend_source)],
        ...billingDetailRows(data, theme),
      ]);
      printNextCommands(io.stdout, [
        `sleepwalker ci score ${shellQuote(url)} --json`,
        `sleepwalker ci run ${shellQuote(url)} --depth full`,
      ], theme);
    });
    return;
  }

  if (command === "trends") {
    const url = urlArg(args.slice(1), flags, "Usage: sleepwalker ci trends <url> [--language en] [--country US]");
    const payload = await client.post("/v1/content-intelligence/trends/discover", {
      url,
      extraction_mode: flagString(flags, "mode", flagString(flags, "extraction-mode", "")) || undefined,
      language: flagString(flags, "language") || undefined,
      country: flagString(flags, "country") || undefined,
    });
    output(io.stdout, flags, payload, (response) => {
      // The engine wraps the result in `trend_discovery`.
      const data = response.trend_discovery || response;
      if (data.trend_discovery_issue || data.blocked || data.site_error) {
        io.stdout.write(`${oneLine(data.issue_message || data.blocked_message || data.site_error_message) || "No trends could be found for this page."}\n`);
        return;
      }
      const industry = oneLine(data.industry);
      io.stdout.write(`${theme.ci(industry ? `Trends in ${industry}` : "Trends")}\n\n`);
      const trends = (data.trends || []).map((trend) => ({ topic: oneLine(trend.topic), relevance: oneLine(trend.relevance) }));
      const width = Math.max(0, ...trends.map((trend) => trend.relevance.length));
      printList(io.stdout, trends, ({ topic, relevance }) => `${theme.ci(relevance.padEnd(width))}  ${topic}`);
      io.stdout.write("\n");
      printKeyValue(io.stdout, billingDetailRows(data, theme), theme);
      printNextCommands(io.stdout, [`sleepwalker ci score ${shellQuote(url)}`], theme);
    });
    return;
  }

  if (command === "run") {
    const url = urlArg(args.slice(1), flags, "Usage: sleepwalker ci run <url> [--depth score|full]");
    const payload = await client.post("/v1/content-intelligence/runs", {
      url,
      analysis_depth: flagString(flags, "depth", "full"),
      language: flagString(flags, "language", "en"),
      country: flagString(flags, "country", "US"),
      idempotency_key: flagString(flags, "idempotency-key") || undefined,
    });
    if (flagBool(flags, "watch")) {
      const watched = await pollUntilDone({
        client,
        io,
        stdout: io.stdout,
        flags,
        path: `/v1/content-intelligence/runs/${payload.run_id}`,
        query: { include_result: true },
        type: "Content Intelligence",
        theme,
      });
      output(io.stdout, flags, watched, printContentResults);
    } else {
      output(io.stdout, flags, payload, printContentSummary);
    }
    return;
  }

  if (command === "status") {
    const runId = requireArg(args[1], "Usage: sleepwalker ci status <run_id> [--result]");
    const withResult = flagBool(flags, "result");
    const payload = await client.get(`/v1/content-intelligence/runs/${encodeURIComponent(runId)}`, {
      query: { include_result: withResult },
    });
    output(io.stdout, flags, payload, withResult ? printContentResults : printContentSummary);
    return;
  }

  if (command === "list") {
    const payload = await client.get("/v1/content-intelligence/runs", {
      query: {
        limit: flagNumber(flags, "limit", 20),
        status: flagString(flags, "status", ""),
        starting_after: flagString(flags, "starting-after", ""),
      },
    });
    output(io.stdout, flags, payload, (data) => {
      printList(io.stdout, data.runs || [], (run) => `${theme.id(run.run_id || run.id)}  ${styleStatus(theme, run.status)}  ${theme.info(run.url || "")}`);
    });
    return;
  }

  throw makeError("Unknown ci command. Run `sleepwalker --help`.");
}

async function handleOkf(args, flags, io) {
  const theme = io.theme;
  const usage = "Usage: sleepwalker okf export <url> [--content | --technical] [--out <dir>] [--force]";
  if (args[0] !== "export") {
    throw makeError(usage);
  }
  // Flag parsing takes the next token as a flag value, so a mode flag typed
  // before the URL swallows it; adopt it back and treat the flag as boolean.
  let urlArg = args[1] || flagString(flags, "url", "");
  for (const modeFlag of ["content", "technical"]) {
    if (!urlArg && typeof flags[modeFlag] === "string" && /^https?:\/\//i.test(flags[modeFlag])) {
      urlArg = flags[modeFlag];
      flags[modeFlag] = true;
    }
  }
  // Default exports everything; --content and --technical narrow the bundle.
  const contentFlag = flagBool(flags, "content");
  const technicalFlag = flagBool(flags, "technical");
  const includeContent = contentFlag || !technicalFlag;
  const technical = technicalFlag || !contentFlag;
  const url = requireArg(urlArg, `${usage}\nPut flags after the URL.`);
  const page = await fetchPage(url, {
    fetchImpl: io.fetch || globalThis.fetch,
    lookup: io.lookup,
    requestHeaders: { "user-agent": okfUserAgent(VERSION), accept: "text/html,application/xhtml+xml" },
  });
  const finalUrl = page.url;
  const extraNotes = [];
  const contentType = page.headers["content-type"] || "";
  if (contentType && !/html|xml/i.test(contentType)) {
    extraNotes.push(`response content-type was ${contentType.split(";")[0].trim()}; extraction may be unreliable`);
  }
  if (page.truncated) {
    extraNotes.push(`page exceeded ${MAX_PAGE_BYTES} bytes; extraction used the truncated beginning`);
    if (technical) {
      extraNotes.push("technical: extraction ran on truncated HTML; the tag inventory may be incomplete");
    }
  }

  // The technical snapshot needs only what the one page fetch already
  // produced: the final response headers and the redirect chain.
  const technicalInput = technical
    ? { headers: page.headers, redirectChain: page.chain }
    : undefined;

  const now = new Date().toISOString();
  const { files, summary } = buildBundle({
    url: finalUrl,
    html: page.html,
    now,
    cliVersion: VERSION,
    extraNotes,
    technical: technicalInput,
    includeContent,
  });
  const outDir = flagString(flags, "out", "") || defaultOutDir(finalUrl);
  const { dir } = await writeBundle(outDir, files, { force: flagBool(flags, "force", false) });

  const payload = {
    url: finalUrl,
    out: dir,
    okf_version: "0.1",
    credits: 0,
    concepts: summary.conceptCount,
    content: Boolean(summary.content),
    technical: Boolean(summary.technical),
    files: summary.files,
    notes: summary.notes,
  };
  output(io.stdout, flags, payload, (data) => {
    io.stdout.write(`${theme.accent("OKF bundle created")}\n\n`);
    const conceptLabel =
      data.content && data.technical
        ? "content + technical (what AI crawlers see without running JS)"
        : data.technical
          ? "technical (what AI crawlers see without running JS)"
          : "content";
    printKeyValue(
      io.stdout,
      [
        ["URL", theme.info(data.url)],
        ["Output", data.out],
        ["Concepts", conceptLabel],
        ["Files", String(data.files.length)],
        ["Credits", "0 (ran on this machine, no engine needed)"],
      ],
      theme,
    );
    if (data.notes && data.notes.length) {
      io.stdout.write(`\n${theme.muted(`note: ${data.notes.join("; ")}`)}\n`);
    }
    printNextCommands(
      io.stdout,
      [
        `sleepwalker okf export ${shellQuote(data.url)} --json`,
        `sleepwalker ci score ${shellQuote(data.url)}  # full analysis on your engine (API key, uses credits)`,
      ],
      theme,
    );
  });
}

export async function runCli(argv, io) {
  const { positional, flags } = parseFlags(argv);
  io.theme = createTheme({ env: io.env, stdout: io.stdout });
  const command = positional[0];
  const rest = positional.slice(1);

  if (flagBool(flags, "version") || command === "version") {
    io.stdout.write(`${VERSION}\n`);
    return;
  }
  if (command === "commands" || flagBool(flags, "help-all") || (command === "help" && rest[0] === "commands")) {
    io.stdout.write(renderCommandsHelp(io.theme));
    return;
  }
  if ((!command && isInteractiveSession(io, flags)) || command === "menu") {
    await handleInteractiveMenu(flags, io);
    return;
  }
  if (!command || flagBool(flags, "help") || command === "help") {
    io.stdout.write(renderHelp(io.theme, readSetupState(io)));
    return;
  }

  try {
    if (command === "init") {
      await handleInit(flags, io);
    } else if (command === "config") {
      await handleConfig(rest, flags, io);
    } else if (command === "doctor") {
      await handleDoctor(flags, io);
    } else if (command === "auth" || command === "login") {
      await handleAuth(command === "login" ? ["login"] : rest, flags, io);
    } else if (command === "credits" || command === "usage") {
      await handleUsage(flags, io);
    } else if (command === "activity") {
      await handleActivity(rest, flags, io);
    } else if (command === "tests") {
      await handleTests(rest, flags, io);
    } else if (command === "reports") {
      await handleReports(rest, flags, io);
    } else if (command === "page") {
      await handlePage(rest, flags, io);
    } else if (command === "visibility") {
      await handleVisibility(rest, flags, io);
    } else if (command === "ci" || command === "content") {
      await handleCi(rest, flags, io);
    } else if (command === "okf") {
      await handleOkf(rest, flags, io);
    } else {
      throw makeError(`Unknown command: ${command}. Run \`sleepwalker --help\`.`);
    }
  } catch (error) {
    if (error instanceof SleepwalkerApiError && flagBool(flags, "json")) {
      printJson(io.stdout, {
        error: error.message,
        status: error.status,
        payload: error.payload,
      });
    } else if (error && error.payload && flagBool(flags, "json")) {
      printJson(io.stdout, error.payload);
    }
    throw error;
  }
}

export async function main(argv, io) {
  await runCli(argv, io);
}
