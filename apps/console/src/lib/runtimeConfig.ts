/**
 * Runtime configuration for the console.
 *
 * Each value is read from `window.__SLEEPWALKER_CONFIG__` first (written to
 * /config.js when the console container starts) and then from the matching
 * VITE_* build-time variable. Read configuration through these helpers instead
 * of `import.meta.env`, so one built image works with any backend.
 */

export interface SleepwalkerRuntimeConfig {
  supabaseUrl?: unknown
  supabaseAnonKey?: unknown
  engineApiUrl?: unknown
  mcpServerUrl?: unknown
  mcpEnableWriteTools?: unknown
  docsUrl?: unknown
}

declare global {
  interface Window {
    __SLEEPWALKER_CONFIG__?: SleepwalkerRuntimeConfig
  }
}

export interface ResolvedRuntimeConfig {
  supabaseUrl: string
  supabaseAnonKey: string
  engineApiUrl: string
  mcpServerUrl: string
  mcpEnableWriteTools: boolean
  docsUrl: string
}

export const DEFAULT_DOCS_URL = 'https://github.com/followanton/sleepwalker/tree/main/apps/docs/src/content/docs'

/** Environment variable names, used in messages that tell operators what to set. */
export const REQUIRED_CONFIG_ENV = {
  supabaseUrl: 'VITE_SUPABASE_URL',
  supabaseAnonKey: 'VITE_SUPABASE_ANON_KEY',
  engineApiUrl: 'VITE_ENGINE_API_URL',
} as const

function runtimeValues(): SleepwalkerRuntimeConfig {
  if (typeof window === 'undefined') return {}
  const value = window.__SLEEPWALKER_CONFIG__
  return value && typeof value === 'object' ? value : {}
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function firstText(runtimeValue: unknown, buildValue: unknown): string {
  return text(runtimeValue) || text(buildValue)
}

/** Returns the URL without trailing slashes, or '' when it is not an http(s) URL. */
export function normalizeHttpUrl(value: string): string {
  if (!value) return ''
  try {
    const parsed = new URL(value)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
    if (parsed.username || parsed.password) return ''
  } catch {
    return ''
  }
  return value.replace(/\/+$/, '')
}

function parseBoolean(value: unknown): boolean | null {
  if (typeof value === 'boolean') return value
  const normalized = text(value).toLowerCase()
  if (['true', '1', 'yes', 'on'].includes(normalized)) return true
  if (['false', '0', 'no', 'off'].includes(normalized)) return false
  return null
}

export function getRuntimeConfig(): ResolvedRuntimeConfig {
  const runtime = runtimeValues()
  const env = import.meta.env
  return {
    supabaseUrl: normalizeHttpUrl(firstText(runtime.supabaseUrl, env.VITE_SUPABASE_URL)),
    supabaseAnonKey: firstText(runtime.supabaseAnonKey, env.VITE_SUPABASE_ANON_KEY),
    engineApiUrl: normalizeHttpUrl(firstText(runtime.engineApiUrl, env.VITE_ENGINE_API_URL)),
    mcpServerUrl: normalizeHttpUrl(firstText(runtime.mcpServerUrl, env.VITE_MCP_SERVER_URL)),
    mcpEnableWriteTools:
      parseBoolean(runtime.mcpEnableWriteTools)
      ?? parseBoolean(env.VITE_MCP_ENABLE_WRITE_TOOLS)
      ?? true,
    docsUrl: normalizeHttpUrl(firstText(runtime.docsUrl, env.VITE_DOCS_URL)) || DEFAULT_DOCS_URL,
  }
}

/** Names of required settings that are missing or not valid URLs. */
export function getMissingRequiredConfig(config: ResolvedRuntimeConfig = getRuntimeConfig()): string[] {
  const missing: string[] = []
  if (!config.supabaseUrl) missing.push(REQUIRED_CONFIG_ENV.supabaseUrl)
  if (!config.supabaseAnonKey) missing.push(REQUIRED_CONFIG_ENV.supabaseAnonKey)
  if (!config.engineApiUrl) missing.push(REQUIRED_CONFIG_ENV.engineApiUrl)
  return missing
}

/**
 * MCP endpoint shown in the console. Uses the configured URL; for a local
 * engine on port 8000 it assumes the MCP server runs on port 8002.
 */
export function getMcpEndpointUrl(config: ResolvedRuntimeConfig = getRuntimeConfig()): string {
  if (config.mcpServerUrl) return config.mcpServerUrl
  const local = config.engineApiUrl.match(/^(http:\/\/(?:localhost|127\.0\.0\.1)):8000$/)
  return local ? `${local[1]}:8002/mcp` : ''
}

const GITHUB_SOURCE_VIEW = /^https:\/\/github\.com\/[^/]+\/[^/]+\/(?:tree|blob)\//

/**
 * Link to a documentation page. `page` is the Markdown source path under
 * apps/docs/src/content/docs, for example `mcp/setup.md` or `api/index.md`.
 * A GitHub source view links to the file, a published docs site to the page.
 */
export function docsLink(page: string, config: ResolvedRuntimeConfig = getRuntimeConfig()): string {
  const base = config.docsUrl
  const file = page.replace(/^\/+/, '')
  if (!file) return base
  if (GITHUB_SOURCE_VIEW.test(base)) return `${base}/${file}`
  const route = file.replace(/\.mdx?$/, '').replace(/(?:^|\/)index$/, '')
  return route ? `${base}/${route}/` : `${base}/`
}
