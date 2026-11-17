/**
 * Extract a normalized domain from a URL string.
 * Strips the `www.` prefix so `www.example.com` and `example.com` are treated
 * as the same site. Returns an empty string if the URL cannot be parsed.
 *
 * Callers that need a non-empty fallback (e.g. UI grouping of malformed URLs)
 * should do `getDomainFromUrl(u) || u`.
 */
export function getDomainFromUrl(url: string): string {
  try {
    let normalized = url.trim()
    if (!normalized) return ''
    if (!normalized.startsWith('http://') && !normalized.startsWith('https://')) {
      normalized = 'https://' + normalized
    }
    return new URL(normalized).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}
