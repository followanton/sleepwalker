import { getApiBaseUrl, getApiKey, getApiKeySource, readConfig } from "./config.js";

export class SleepwalkerApiError extends Error {
  constructor(message, { status, payload } = {}) {
    super(message);
    this.name = "SleepwalkerApiError";
    this.status = status;
    this.payload = payload;
  }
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
      throw new SleepwalkerApiError(
        "No API key configured. Set SLEEPWALKER_API_KEY or run `sleepwalker auth key set <key>`.",
        { status: 401 },
      );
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

    // Redirects are not followed: the request, its body and the API key only
    // go to the address that passed validation.
    const response = await fetchImpl(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      redirect: "manual",
    });
    if (response.status >= 300 && response.status < 400) {
      throw new SleepwalkerApiError(
        `The engine answered with a redirect (HTTP ${response.status}). The CLI does not follow redirects. `
          + "Set the engine's final address with SLEEPWALKER_API_BASE_URL or `sleepwalker config set api-base-url <url>`.",
        { status: response.status },
      );
    }

    const text = await response.text();
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { raw: text };
      }
    }

    if (!response.ok) {
      const detail = payload && payload.detail ? payload.detail : payload;
      let message = typeof detail === "string"
        ? detail
        : detail && typeof detail === "object" && detail.error
          ? detail.error
          : `Sleepwalker API returned HTTP ${response.status}`;
      if (message === "API key is missing required scope") {
        message = "This API key cannot run the requested action. Create a key with Allow actions on the API page of your Sleepwalker console.";
      }
      throw new SleepwalkerApiError(message, { status: response.status, payload });
    }

    return payload;
  }

  return {
    baseUrl,
    apiKeySource,
    request,
    get: (pathname, options) => request("GET", pathname, options),
    post: (pathname, body, options = {}) => request("POST", pathname, { ...options, body }),
  };
}
