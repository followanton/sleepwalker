/**
 * Search traces: the web searches an AI ran before it answered.
 *
 * The engine stores one trace with each AI Visibility answer as
 * `search_trace` (see apps/engine/sleepwalker/search_trace.py). The console
 * still treats it as untrusted input: `normalizeSearchTrace` re-checks the
 * version 1 shape, keeps only http and https page addresses, strips control
 * characters from text and caps how much is rendered.
 *
 * One search groups the queries the AI ran together with the pages that
 * search returned. A trace does not say which query found which page.
 */

export const SEARCH_TRACE_VERSION = 1

/** The most the console renders. The engine stores no more than this either. */
export const SEARCH_TRACE_LIMITS = {
  searches: 20,
  /** Across all searches. */
  queries: 50,
  /** Across all searches. */
  pages: 100,
  openedPages: 20,
  queryChars: 400,
  titleChars: 300,
  urlChars: 2048,
} as const

export type SearchTraceStatus = 'reported' | 'no_searches' | 'not_reported' | 'off'

export interface SearchTracePage {
  /** Absolute http or https address. */
  url: string
  /** Plain text, or null when the AI reported no title. */
  title: string | null
}

export interface SearchTraceSearch {
  queries: string[]
  pages: SearchTracePage[]
}

export interface SearchTrace {
  status: SearchTraceStatus
  searches: SearchTraceSearch[]
  /** Pages the model opened directly (ChatGPT only). */
  openedPages: SearchTracePage[]
  /** Every distinct page the model opened, including pages that are not shown. */
  openedPageCount: number
  /** Every search the AI reported, including searches that are not shown. */
  searchCount: number
  /** Every query the AI reported, including queries that are not shown. */
  queryCount: number
  /** Distinct pages the searches returned, including pages that are not shown. */
  sourceCount: number
  /** False when the AI reported its queries but not the pages they returned. */
  sourcesReported: boolean
  /** True when some searches, queries, pages or text were cut. */
  truncated: boolean
}

const STATUSES: readonly string[] = ['reported', 'no_searches', 'not_reported', 'off']

// C0 and C1 control characters, plus the bidirectional embedding, override and
// isolate characters that can make a title or query read differently.
const UNSAFE_TEXT = /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g

type JsonObject = Record<string, unknown>

function isObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asList(value: unknown): readonly unknown[] {
  return Array.isArray(value) ? value : []
}

function asCount(value: unknown): number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : 0
}

function cleanText(value: unknown, maxChars: number): string {
  if (typeof value !== 'string') return ''
  const text = value.replace(UNSAFE_TEXT, ' ').replace(/\s+/g, ' ').trim()
  if (text.length <= maxChars) return text
  let cut = text.slice(0, maxChars)
  // Do not leave half of a surrogate pair (an emoji, for example) at the end.
  if (/[\ud800-\udbff]$/.test(cut)) cut = cut.slice(0, -1)
  return `${cut.trimEnd()}…`
}

/** Identity of a page, as the engine counts distinct pages: no scheme, case or trailing slash. */
function pageKey(url: string): string {
  const address = url.replace(/^[a-z][a-z\d+.-]*:\/\//i, '')
  const queryStart = address.indexOf('?')
  const path = queryStart === -1 ? address : address.slice(0, queryStart)
  const query = queryStart === -1 ? '' : address.slice(queryStart)
  // A loop, not a regular expression: /\/+$/ slows down sharply on long runs of slashes.
  let end = path.length
  while (end > 0 && path.charCodeAt(end - 1) === 47) end -= 1
  return `${path.slice(0, end)}${query}`.toLowerCase()
}

function emptyTrace(status: SearchTraceStatus): SearchTrace {
  return {
    status,
    searches: [],
    openedPages: [],
    openedPageCount: 0,
    searchCount: 0,
    queryCount: 0,
    sourceCount: 0,
    sourcesReported: false,
    truncated: false,
  }
}

/**
 * Returns the address as an absolute http or https URL, or null. Everything
 * else (javascript:, data:, relative or unparsable addresses) is rejected, so
 * only these addresses are ever rendered as links. A user name or password in
 * the address is dropped.
 */
export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const raw = value.trim()
  if (!raw || raw.length > SEARCH_TRACE_LIMITS.urlChars) return null
  let parsed: URL
  try {
    parsed = new URL(raw)
  } catch {
    return null
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
  if (!parsed.hostname) return null
  parsed.username = ''
  parsed.password = ''
  return parsed.href.length > SEARCH_TRACE_LIMITS.urlChars ? null : parsed.href
}

function toPage(value: unknown): SearchTracePage | null {
  if (!isObject(value)) return null
  const url = safeHttpUrl(value.url)
  if (!url) return null
  return { url, title: cleanText(value.title, SEARCH_TRACE_LIMITS.titleChars) || null }
}

/**
 * Checks a stored `search_trace` and returns it in a shape that is safe to
 * render, or null when there is nothing to show: no trace, a version other
 * than 1 or an unknown status.
 *
 * Only `reported` traces keep their lists. Queries are plain text, pages need
 * an http or https address, and anything over SEARCH_TRACE_LIMITS is left out
 * (which sets `truncated`). The counts are never lower than what is shown. A
 * `reported` trace with nothing usable left becomes `not_reported`, as the
 * engine does when it reads a stored trace.
 */
export function normalizeSearchTrace(value: unknown): SearchTrace | null {
  if (!isObject(value) || value.version !== SEARCH_TRACE_VERSION) return null
  const status = value.status
  if (typeof status !== 'string' || !STATUSES.includes(status)) return null
  if (status !== 'reported') return emptyTrace(status as SearchTraceStatus)

  const limits = SEARCH_TRACE_LIMITS
  let truncated = value.truncated === true
  const searches: SearchTraceSearch[] = []
  const distinctPages = new Set<string>()
  let queryTotal = 0
  let pageTotal = 0

  for (const raw of asList(value.searches)) {
    if (!isObject(raw)) continue
    if (searches.length >= limits.searches) {
      truncated = true
      break
    }

    const queries: string[] = []
    const seenQueries = new Set<string>()
    for (const item of asList(raw.queries)) {
      const query = cleanText(item, limits.queryChars)
      if (!query || seenQueries.has(query)) continue
      if (queryTotal >= limits.queries) {
        truncated = true
        break
      }
      seenQueries.add(query)
      queries.push(query)
      queryTotal += 1
    }

    const pages: SearchTracePage[] = []
    const seenPages = new Set<string>()
    for (const item of asList(raw.sources)) {
      const page = toPage(item)
      if (!page) continue
      const key = pageKey(page.url)
      if (seenPages.has(key)) continue
      if (pageTotal >= limits.pages) {
        truncated = true
        break
      }
      seenPages.add(key)
      distinctPages.add(key)
      pages.push(page)
      pageTotal += 1
    }

    if (queries.length || pages.length) searches.push({ queries, pages })
  }

  const openedPages: SearchTracePage[] = []
  const seenOpened = new Set<string>()
  for (const item of asList(value.opened_pages)) {
    const url = safeHttpUrl(item)
    if (!url) continue
    const key = pageKey(url)
    if (seenOpened.has(key)) continue
    if (openedPages.length >= limits.openedPages) {
      truncated = true
      break
    }
    seenOpened.add(key)
    openedPages.push({ url, title: null })
  }

  if (!searches.length && !openedPages.length) return emptyTrace('not_reported')

  return {
    status: 'reported',
    searches,
    openedPages,
    openedPageCount: Math.max(asCount(value.opened_page_count), openedPages.length),
    searchCount: Math.max(asCount(value.search_count), searches.length),
    queryCount: Math.max(asCount(value.query_count), queryTotal),
    sourceCount: Math.max(asCount(value.source_count), distinctPages.size),
    sourcesReported: value.sources_reported === true || pageTotal > 0,
    truncated,
  }
}

function countOf(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`
}

/**
 * Header line for a reported trace, such as "2 searches, 8 queries, 48 pages".
 * The pages part is left out when the AI did not report the pages. The counts
 * include anything that was cut from the lists.
 */
export function searchTraceSummary(trace: SearchTrace): string {
  const opened = trace.openedPageCount
  if (trace.searchCount === 0 && opened > 0) return countOf(opened, 'page opened', 'pages opened')
  const parts = [
    countOf(trace.searchCount, 'search', 'searches'),
    countOf(trace.queryCount, 'query', 'queries'),
  ]
  if (trace.sourcesReported) parts.push(countOf(trace.sourceCount, 'page', 'pages'))
  return parts.join(', ')
}

/**
 * A short, readable form of an address for link text: no scheme, no leading
 * "www.", no fragment, at most `maxChars` characters.
 */
export function shortenUrl(url: string, maxChars = 80): string {
  let text = url
  try {
    const parsed = new URL(url)
    const path = parsed.pathname === '/' && !parsed.search ? '' : parsed.pathname
    text = `${parsed.host.replace(/^www\./, '')}${path}${parsed.search}`
  } catch {
    // Not a URL: show it as given.
  }
  return text.length > maxChars ? `${text.slice(0, maxChars - 1)}…` : text
}

/** Link text for a page: its title, or else the shortened address. */
export function searchTracePageLabel(page: SearchTracePage): string {
  return page.title || shortenUrl(page.url)
}

/**
 * Host of a site address, lowercased and without a leading "www.". Accepts a
 * full URL or a bare domain such as "example.com". Returns "" when the value
 * cannot be read as an address.
 */
export function siteHost(value: unknown): string {
  if (typeof value !== 'string') return ''
  const raw = value.trim()
  if (!raw) return ''
  try {
    const parsed = new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`)
    return parsed.hostname.replace(/\.$/, '').replace(/^www\./, '')
  } catch {
    return ''
  }
}

/** Distinct hosts of the tracked site, from its URL and its domain. */
export function trackedSiteHosts(...values: unknown[]): string[] {
  return [...new Set(values.map(siteHost).filter(host => host !== ''))]
}

/**
 * Whether a page belongs to the tracked site: the same host, with or without
 * a leading "www.". Other subdomains do not count, so shop.example.com is not
 * example.com. This is the rule the engine uses to classify citations and the
 * console uses to highlight them.
 */
export function isTrackedSitePage(pageUrl: string, trackedHosts: readonly string[]): boolean {
  if (!trackedHosts.length) return false
  const host = siteHost(pageUrl)
  return host !== '' && trackedHosts.includes(host)
}
