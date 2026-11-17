/**
 * The Content-Security-Policy in index.html allows network requests only to
 * 'self' plus this token. The Vite plugin (vite.config.ts) and the container
 * entrypoint (docker/entrypoint.sh) replace it with the origins of the
 * configured Supabase, engine and MCP URLs.
 */
export const CONNECT_SRC_TOKEN = '__SLEEPWALKER_CONNECT_SRC__'

/** Unique http(s) origins of the given URLs, in order. Empty and invalid values are skipped. */
export function connectSrcOrigins(urls: ReadonlyArray<string | undefined>): string[] {
  const origins: string[] = []
  for (const value of urls) {
    const raw = (value || '').trim()
    if (!raw) continue
    let parsed: URL
    try {
      parsed = new URL(raw)
    } catch {
      continue
    }
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') continue
    if (!origins.includes(parsed.origin)) origins.push(parsed.origin)
  }
  return origins
}

/** Replaces the token with the origins; leaves the HTML unchanged when there are none. */
export function applyConnectSrc(html: string, origins: readonly string[]): string {
  if (origins.length === 0) return html
  return html.split(CONNECT_SRC_TOKEN).join(origins.join(' '))
}
