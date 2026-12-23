import {
  ADD_CREDITS_COMMAND,
  CREATE_KEY_COMMAND,
  NO_KEY_HELP,
  getApiBaseUrl,
  getApiKey,
  getApiKeySource,
  readConfig,
} from "./config.js";
import { asList } from "./format.js";

export class SleepwalkerApiError extends Error {
  constructor(message, { status, payload } = {}) {
    super(message);
    this.name = "SleepwalkerApiError";
    this.status = status;
    this.payload = payload;
  }
}

// What the engine answers when it does not have a route or, up to version 0.1.0,
// keeps it for its web console. When it only does not find a test or a run, it
// names that, for example "Test not found".
const NO_SUCH_COMMAND = new Set(["Not Found", "Method Not Allowed", "Invalid or expired token"]);

// The engine explains an error in `detail`: as a text, as a list of the fields
// that have a wrong value, or as an object. Some objects have no message, only
// codes such as insufficient_credits.
function errorMessage(payload, status, baseUrl) {
  const detail = payload && payload.detail ? payload.detail : payload;
  const fallback = `Sleepwalker API returned HTTP ${status}`;
  // The engine always answers with JSON, so anything else is another server.
  const isOtherServer = (status === 404 || status === 405) && (payload === null || payload.raw !== undefined);
  if (NO_SUCH_COMMAND.has(detail) || isOtherServer) {
    return `The server at ${baseUrl} does not know this command. Either its Sleepwalker is too old, because the `
      + "commands for saved tests need version 0.2.0, or this is not the address of the engine.";
  }
  if (detail === "API key is missing required scope") {
    return `This API key is not allowed to do this. Make a new key on the server, without --read-only: ${CREATE_KEY_COMMAND}`;
  }
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    const problems = detail.map((item) => {
      const field = Array.isArray(item?.loc) ? item.loc.filter((part) => part !== "body").join(".") : "";
      return [field, item?.msg].filter(Boolean).join(": ");
    });
    return problems.filter(Boolean).join("; ") || fallback;
  }
  if (detail?.message) {
    return detail.message;
  }
  const code = detail?.error || detail?.reason;
  if (code === "insufficient_credits") {
    const needed = detail.required_credits ?? detail.estimated_credits;
    const left = detail.available_credits === undefined ? "" : ` and ${detail.available_credits} are left`;
    return `Not enough credits: this needs ${needed}${left}. Credits are the spending limit of an account. `
      + `To add some, run this in the Sleepwalker folder on the server: ${ADD_CREDITS_COMMAND}`;
  }
  if (code === "rate_limited") {
    return `Too many requests: the engine allows ${detail.limit_per_hour} per hour for each API key. `
      + "API_KEY_RATE_LIMIT_PER_HOUR on the server changes that.";
  }
  return [code, ...asList(detail?.errors)].filter(Boolean).join(": ") || fallback;
}

export function createApiClient({ env = process.env, fetchImpl = globalThis.fetch } = {}) {
  if (typeof fetchImpl !== "function") {
    throw new Error("This Node.js runtime does not expose fetch. Use Node.js 20 or newer.");
  }
  const config = readConfig(env);
  // getApiBaseUrl validates the address and throws for a refused one, such
  // as plain http to another machine. No client exists for an unchecked
  // address, so no request and no API key can go to it.
  const baseUrl = getApiBaseUrl(env, config);
  const apiKey = getApiKey(env, config);
  const apiKeySource = getApiKeySource(env, config).source;

  async function request(method, pathname, { query, body, requireAuth = true } = {}) {
    if (requireAuth && !apiKey) {
      throw new SleepwalkerApiError(`No API key configured. ${NO_KEY_HELP}`, { status: 401 });
    }

    // Append the path to the engine address, so an address with a path
    // prefix keeps it. The result must stay on the same origin.
    const url = new URL(`${baseUrl}${pathname.startsWith("/") ? "" : "/"}${pathname}`);
    if (url.origin !== new URL(baseUrl).origin) {
      throw new SleepwalkerApiError("Refused to send a request outside the configured engine address.");
    }
    for (const [key, value] of Object.entries(query || {})) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }

    const headers = {
      Accept: "application/json",
    };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    if (apiKey) {
      headers.Authorization = `Bearer ${apiKey}`;
    }

    let response;
    let text;
    try {
      // Redirects are not followed: the request, its body and the API key only
      // go to the address that passed validation.
      response = await fetchImpl(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        redirect: "manual",
      });
      text = await response.text();
    } catch (error) {
      // fetch itself only says "fetch failed" and puts the reason in the cause.
      const reason = error.cause?.code || error.cause?.message || error.message;
      throw new Error(
        `No answer from the engine at ${baseUrl} (${reason}). Check that it runs, and set its address `
          + "with SLEEPWALKER_API_BASE_URL or `sleepwalker config set api-base-url <url>`.",
        { cause: error.cause },
      );
    }
    if (response.status >= 300 && response.status < 400) {
      throw new SleepwalkerApiError(
        `The engine answered with a redirect (HTTP ${response.status}). The CLI does not follow redirects. `
          + "Set the engine's final address with SLEEPWALKER_API_BASE_URL or `sleepwalker config set api-base-url <url>`.",
        { status: response.status },
      );
    }

    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { raw: text };
      }
    }

    if (!response.ok) {
      throw new SleepwalkerApiError(errorMessage(payload, response.status, baseUrl), { status: response.status, payload });
    }

    return payload;
  }

  return {
    baseUrl,
    apiKeySource,
    request,
    get: (pathname, options) => request("GET", pathname, options),
    post: (pathname, body, options = {}) => request("POST", pathname, { ...options, body }),
    patch: (pathname, body, options = {}) => request("PATCH", pathname, { ...options, body }),
    delete: (pathname, options) => request("DELETE", pathname, options),
  };
}
