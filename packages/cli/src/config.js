import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

// The engine address used when nothing else is configured: an engine running
// on this machine. Every other part of the CLI reads the default from here.
export const DEFAULT_API_BASE_URL = "http://localhost:8000";

// The admin command on the server that runs the engine.
const MANAGE = "docker compose -f deploy/compose/docker-compose.yml exec engine python manage.py";

// Without --read-only or --scopes the key may do everything.
export const CREATE_KEY_COMMAND = `${MANAGE} keys create --name laptop`;
export const ADD_CREDITS_COMMAND = `${MANAGE} credits add 500`;

// What to do without an API key. `login` asks for the key, so that it does not
// end up in the history of the shell.
export const NO_KEY_HELP = "Store one with `sleepwalker login`, or set SLEEPWALKER_API_KEY. "
  + `To make one, run this in the Sleepwalker folder on the server: ${CREATE_KEY_COMMAND}`;

export function configDir(env = process.env) {
  if (env.SLEEPWALKER_CONFIG_DIR) {
    return env.SLEEPWALKER_CONFIG_DIR;
  }
  return path.join(os.homedir(), ".sleepwalker");
}

export function configPath(env = process.env) {
  return path.join(configDir(env), "config.json");
}

export function readConfig(env = process.env) {
  const file = configPath(env);
  try {
    const raw = fs.readFileSync(file, "utf8");
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch (error) {
    if (error && error.code === "ENOENT") {
      return {};
    }
    // Never repeat the parser's message: it quotes part of the file, which
    // can be part of the stored API key.
    const reason = error instanceof SyntaxError
      ? "the file is not valid JSON"
      : `the file could not be read (${(error && error.code) || "unknown error"})`;
    throw new Error(`Could not read Sleepwalker config at ${file}: ${reason}. Fix or delete the file.`);
  }
}

export function writeConfig(config, env = process.env) {
  const dir = configDir(env);
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  fs.chmodSync(dir, 0o700);
  const file = configPath(env);
  // Write a new file and rename it over the old one: the file is never
  // readable by others while it is written, and a symbolic link at the config
  // path is replaced instead of followed.
  const temporary = path.join(dir, `.config.json.${process.pid}.${Date.now()}.tmp`);
  fs.writeFileSync(temporary, `${JSON.stringify(config, null, 2)}\n`, {
    encoding: "utf8",
    mode: 0o600,
    flag: "wx",
  });
  try {
    fs.renameSync(temporary, file);
  } catch (error) {
    fs.rmSync(temporary, { force: true });
    throw error;
  }
  fs.chmodSync(file, 0o600);
}

export function isLoopbackHost(hostname) {
  const value = String(hostname || "").toLowerCase().replace(/^\[|\]$/g, "");
  if (value === "localhost" || value === "::1") {
    return true;
  }
  if (net.isIP(value) === 4) {
    return value.split(".")[0] === "127";
  }
  return false;
}

function apiBaseUrlError(message, source) {
  const error = new Error(message);
  error.code = "invalid_api_base_url";
  error.exitCode = 1;
  if (source) {
    error.source = source;
  }
  return error;
}

// The one check for an API base URL, whatever its source: the argument of
// `config set api-base-url`, SLEEPWALKER_API_BASE_URL or the stored config
// file. Only http: and https: are accepted, and plain http: only for this
// machine, so the API key never crosses a network unencrypted. Returns the
// normalized address or throws. The messages never repeat the value, because
// an environment variable set by mistake can hold a secret.
export function validateApiBaseUrl(value) {
  const raw = String(value ?? "").trim();
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    throw apiBaseUrlError(
      "Invalid API base URL. Use a full address such as http://localhost:8000 or https://engine.example.com.",
    );
  }
  if (!["https:", "http:"].includes(parsed.protocol)) {
    throw apiBaseUrlError("API base URL must start with https:// or http://.");
  }
  if (parsed.protocol === "http:" && !isLoopbackHost(parsed.hostname)) {
    throw apiBaseUrlError(
      "HTTP API base URLs are only allowed for localhost or loopback addresses. Use https:// for remote API hosts.",
    );
  }
  if (parsed.username || parsed.password) {
    throw apiBaseUrlError(
      "API base URL must not contain a user name or password. Put the API key in SLEEPWALKER_API_KEY or run `sleepwalker login`.",
    );
  }
  if (parsed.search || parsed.hash) {
    throw apiBaseUrlError("API base URL must not contain a query string (?) or a fragment (#).");
  }
  // A path is kept, so an engine served under a prefix such as
  // https://example.com/sleepwalker works.
  return `${parsed.origin}${parsed.pathname}`.replace(/\/+$/, "");
}

// Resolves the API base URL and where it came from. The environment variable
// wins over the stored value, and the default applies when neither is set. A
// configured value that fails validateApiBaseUrl throws here, before any
// request can be built from it. There is no silent fallback to the default.
export function getApiBaseUrlSource(env = process.env, config = readConfig(env)) {
  let source = "default";
  let raw = DEFAULT_API_BASE_URL;
  if (env.SLEEPWALKER_API_BASE_URL) {
    source = "env";
    raw = env.SLEEPWALKER_API_BASE_URL;
  } else if (config.apiBaseUrl) {
    source = "config";
    raw = config.apiBaseUrl;
  }
  try {
    return { source, value: validateApiBaseUrl(raw) };
  } catch (error) {
    if (source === "env") {
      throw apiBaseUrlError(`SLEEPWALKER_API_BASE_URL was refused. ${error.message}`, source);
    }
    throw apiBaseUrlError(
      `The stored API base URL in ${configPath(env)} was refused. ${error.message} `
        + "Replace it with `sleepwalker config set api-base-url <url>` or remove it with `sleepwalker config clear api-base-url`.",
      source,
    );
  }
}

export function getApiBaseUrl(env = process.env, config = readConfig(env)) {
  return getApiBaseUrlSource(env, config).value;
}

export function getApiKey(env = process.env, config = readConfig(env)) {
  return String(env.SLEEPWALKER_API_KEY || config.apiKey || "").trim();
}

export function getApiKeySource(env = process.env, config = readConfig(env)) {
  const envKey = String(env.SLEEPWALKER_API_KEY || "").trim();
  if (envKey) {
    return { source: "env", key: envKey };
  }
  const configKey = String(config.apiKey || "").trim();
  if (configKey) {
    return { source: "config", key: configKey };
  }
  return { source: "missing", key: "" };
}

export function maskApiKey(key) {
  const value = String(key || "");
  if (!value) {
    return "";
  }
  if (value.length <= 14) {
    return `${value.slice(0, 5)}...`;
  }
  return `${value.slice(0, 12)}...${value.slice(-4)}`;
}
