import { describe, expect, it } from 'vitest'
import {
  SEARCH_TRACE_LIMITS,
  isTrackedSitePage,
  normalizeSearchTrace,
  safeHttpUrl,
  searchTracePageLabel,
  searchTraceSummary,
  shortenUrl,
  siteHost,
  trackedSiteHosts,
  type SearchTrace,
  type SearchTraceSearch,
} from './searchTrace'

function stored(overrides: Record<string, unknown> = {}) {
  return {
    version: 1,
    status: 'reported',
    searches: [{ queries: ['best open source uptime monitors'], sources: [{ url: 'https://example.com/uptime', title: 'Uptime tools' }] }],
    opened_pages: [],
    search_count: 1,
    query_count: 1,
    source_count: 1,
    sources_reported: true,
    truncated: false,
    ...overrides,
  }
}

function many<T>(count: number, make: (index: number) => T): T[] {
  return Array.from({ length: count }, (_, index) => make(index))
}

describe('normalizeSearchTrace', () => {
  it('returns null when there is no version 1 trace', () => {
    const values = [
      undefined, null, '', 'reported', 1, true, [], [stored()], {},
      { status: 'reported' },
      stored({ version: 2 }),
      stored({ version: '1' }),
      stored({ status: 'searched' }),
      stored({ status: undefined }),
      stored({ status: 1 }),
    ]
    for (const value of values) expect(normalizeSearchTrace(value)).toBeNull()
  })

  it.each(['no_searches', 'not_reported', 'off'] as const)('keeps only the status of a %s trace', status => {
    expect(normalizeSearchTrace(stored({ status }))).toEqual({
      status,
      searches: [],
      openedPages: [],
      openedPageCount: 0,
      searchCount: 0,
      queryCount: 0,
      sourceCount: 0,
      sourcesReported: false,
      truncated: false,
    })
  })

  it('keeps a reported trace in the order the AI reported it', () => {
    const trace = normalizeSearchTrace(stored({
      searches: [
        {
          queries: ['best open source uptime monitors', 'uptime kuma alternatives'],
          sources: [{ url: 'https://example.com/uptime', title: 'Uptime tools' }, { url: 'https://other.test/list' }],
        },
        { queries: ['status page software'], sources: [] },
      ],
      opened_pages: ['https://docs.example/guide'],
      search_count: 2,
      query_count: 8,
      source_count: 48,
    }))
    expect(trace).toEqual({
      status: 'reported',
      searches: [
        {
          queries: ['best open source uptime monitors', 'uptime kuma alternatives'],
          pages: [
            { url: 'https://example.com/uptime', title: 'Uptime tools' },
            { url: 'https://other.test/list', title: null },
          ],
        },
        { queries: ['status page software'], pages: [] },
      ],
      openedPages: [{ url: 'https://docs.example/guide', title: null }],
      openedPageCount: 1,
      searchCount: 2,
      queryCount: 8,
      sourceCount: 48,
      sourcesReported: true,
      truncated: false,
    })
  })

  it('skips malformed entries, unsafe addresses and control characters', () => {
    const trace = normalizeSearchTrace(stored({
      searches: [
        null,
        'search',
        ['nested'],
        { queries: 'not a list', sources: { url: 'https://example.com/' } },
        {
          queries: [42, null, '', '   ', { q: 'x' }, ' uptime\u0000 tools\u202e ', 'uptime tools'],
          sources: [
            null,
            'https://example.com/plain-string',
            { url: 42 },
            { title: 'No address' },
            { url: 'javascript:alert(1)', title: 'Script' },
            { url: ' JavaScript:alert(1)' },
            { url: 'data:text/html,<b>x</b>' },
            { url: '/relative/path' },
            { url: '//example.com/no-scheme' },
            { url: 'example.com/bare' },
            { url: 'ftp://example.com/file' },
            { url: 'mailto:someone@example.com' },
            { url: 'https://example.com/ok', title: 7 },
            { url: 'https://EXAMPLE.com/ok/' },
          ],
        },
      ],
      opened_pages: ['javascript:alert(1)', 42, 'https://docs.example/guide', 'https://docs.example/guide/'],
      query_count: 'eight',
      source_count: -3,
    }))
    expect(trace?.searches).toEqual([{ queries: ['uptime tools'], pages: [{ url: 'https://example.com/ok', title: null }] }])
    expect(trace?.openedPages).toEqual([{ url: 'https://docs.example/guide', title: null }])
    expect(trace?.queryCount).toBe(1)
    expect(trace?.sourceCount).toBe(1)
    expect(trace?.truncated).toBe(false)
  })

  it('shortens very long queries and titles', () => {
    const trace = normalizeSearchTrace(stored({
      searches: [{ queries: ['q'.repeat(500)], sources: [{ url: 'https://example.com/', title: `t${'\n'.repeat(3)}${'t'.repeat(400)}` }] }],
    }))
    expect(trace?.searches[0]?.queries[0]).toBe(`${'q'.repeat(SEARCH_TRACE_LIMITS.queryChars)}…`)
    expect(trace?.searches[0]?.pages[0]?.title).toBe(`t ${'t'.repeat(SEARCH_TRACE_LIMITS.titleChars - 2)}…`)
  })

  it('caps what it keeps and marks the lists as cut', () => {
    const searches = normalizeSearchTrace(stored({
      searches: many(25, index => ({ queries: [`query ${index}`], sources: [{ url: `https://example.com/${index}` }] })),
      query_count: 25,
      source_count: 25,
    }))
    expect(searches?.searches).toHaveLength(SEARCH_TRACE_LIMITS.searches)
    expect(searches).toMatchObject({ queryCount: 25, sourceCount: 25, truncated: true })

    const queries = normalizeSearchTrace(stored({ searches: [{ queries: many(60, index => `query ${index}`), sources: [] }], query_count: 0 }))
    expect(queries?.searches[0]?.queries).toHaveLength(SEARCH_TRACE_LIMITS.queries)
    expect(queries).toMatchObject({ queryCount: SEARCH_TRACE_LIMITS.queries, truncated: true })

    const pages = normalizeSearchTrace(stored({
      searches: [
        { queries: ['a'], sources: many(80, index => ({ url: `https://a.example/${index}` })) },
        { queries: ['b'], sources: many(80, index => ({ url: `https://b.example/${index}` })) },
      ],
      source_count: 160,
    }))
    expect(pages?.searches.map(search => search.pages.length)).toEqual([80, 20])
    expect(pages).toMatchObject({ sourceCount: 160, truncated: true })

    const opened = normalizeSearchTrace(stored({ opened_pages: many(30, index => `https://docs.example/${index}`) }))
    expect(opened?.openedPages).toHaveLength(SEARCH_TRACE_LIMITS.openedPages)
    expect(opened?.openedPageCount).toBe(SEARCH_TRACE_LIMITS.openedPages)
    expect(opened?.truncated).toBe(true)
    expect(normalizeSearchTrace(stored({ opened_pages: ['https://docs.example/guide'], opened_page_count: 4 }))?.openedPageCount).toBe(4)
  })

  it('keeps the engine truncated flag', () => {
    expect(normalizeSearchTrace(stored({ truncated: true }))?.truncated).toBe(true)
    expect(normalizeSearchTrace(stored({ truncated: 'yes' }))?.truncated).toBe(false)
  })

  it('uses the reported counts, but never fewer than are shown', () => {
    expect(normalizeSearchTrace(stored({ query_count: 8, source_count: 48 }))).toMatchObject({ queryCount: 8, sourceCount: 48 })
    for (const count of [0, -1, 1.5, '8', null, true, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(normalizeSearchTrace(stored({ query_count: count, source_count: count }))).toMatchObject({ queryCount: 1, sourceCount: 1 })
    }
  })

  it('counts a page that two searches returned once', () => {
    const trace = normalizeSearchTrace(stored({
      searches: [
        { queries: ['a'], sources: [{ url: 'https://example.com/x' }] },
        { queries: ['b'], sources: [{ url: 'http://example.com/x/' }, { url: 'https://example.com/y' }] },
      ],
      source_count: 0,
    }))
    expect(trace?.searches.map(search => search.pages.length)).toEqual([1, 2])
    expect(trace?.sourceCount).toBe(2)
  })

  it('knows when the AI reported queries but not pages', () => {
    const trace = normalizeSearchTrace(stored({ searches: [{ queries: ['a', 'b'] }], sources_reported: false, query_count: 2, source_count: 0 }))
    expect(trace).toMatchObject({ status: 'reported', sourcesReported: false, queryCount: 2 })
    expect(trace?.searches).toEqual([{ queries: ['a', 'b'], pages: [] }])
    // Pages that are present were reported, whatever the flag says.
    expect(normalizeSearchTrace(stored({ sources_reported: false }))?.sourcesReported).toBe(true)
    expect(normalizeSearchTrace(stored({ sources_reported: 'yes', searches: [{ queries: ['a'] }] }))?.sourcesReported).toBe(false)
  })

  it('reads a trace whose page lists were left out, keeping the page count', () => {
    const trace = normalizeSearchTrace(stored({ searches: [{ queries: ['a'] }], query_count: 1, source_count: 48, sources_reported: true }))
    expect(trace).toMatchObject({ sourcesReported: true, sourceCount: 48, searches: [{ queries: ['a'], pages: [] }] })
  })

  it('takes the search count from the trace and never shows fewer than it lists', () => {
    expect(normalizeSearchTrace(stored({ search_count: 26 }))?.searchCount).toBe(26)
    for (const count of [undefined, 0, -1, 'two', true, 1.5]) {
      expect(normalizeSearchTrace(stored({ search_count: count }))?.searchCount).toBe(1)
    }
  })

  it('keeps a trace that only opened pages', () => {
    const trace = normalizeSearchTrace(stored({ searches: [], opened_pages: ['https://docs.example/guide'], query_count: 0, source_count: 0, sources_reported: false }))
    expect(trace).toMatchObject({ status: 'reported', searches: [], openedPages: [{ url: 'https://docs.example/guide', title: null }] })
  })

  it('treats a reported trace with nothing usable left as not reported', () => {
    const unusable = stored({ searches: [{ queries: ['', 7], sources: [{ url: 'javascript:alert(1)' }] }], opened_pages: ['data:,x'] })
    expect(normalizeSearchTrace(unusable)?.status).toBe('not_reported')
    expect(normalizeSearchTrace(stored({ searches: undefined, opened_pages: undefined }))?.status).toBe('not_reported')
  })
})

describe('searchTraceSummary', () => {
  const search = (): SearchTraceSearch => ({ queries: ['a'], pages: [{ url: 'https://example.com/', title: null }] })
  const trace = (overrides: Partial<SearchTrace> = {}): SearchTrace => ({
    status: 'reported',
    searches: [search()],
    openedPages: [],
    openedPageCount: 0,
    searchCount: 1,
    queryCount: 1,
    sourceCount: 1,
    sourcesReported: true,
    truncated: false,
    ...overrides,
  })

  it('counts searches, queries and pages with the right plurals', () => {
    expect(searchTraceSummary(trace({ searches: [search(), search()], searchCount: 2, queryCount: 8, sourceCount: 48 }))).toBe('2 searches, 8 queries, 48 pages')
    expect(searchTraceSummary(trace())).toBe('1 search, 1 query, 1 page')
    expect(searchTraceSummary(trace({ queryCount: 0, sourceCount: 0 }))).toBe('1 search, 0 queries, 0 pages')
  })

  it('leaves out the pages when the AI did not report them', () => {
    expect(searchTraceSummary(trace({ queryCount: 3, sourceCount: 0, sourcesReported: false }))).toBe('1 search, 3 queries')
  })

  it('counts everything the AI reported when the lists were cut', () => {
    expect(searchTraceSummary(trace({ searches: many(20, search), searchCount: 26, queryCount: 61, sourceCount: 130, truncated: true })))
      .toBe('26 searches, 61 queries, 130 pages')
  })

  it('counts opened pages when there was no search', () => {
    const page = { url: 'https://docs.example/guide', title: null }
    expect(searchTraceSummary(trace({ searches: [], openedPages: [page], openedPageCount: 1, searchCount: 0, queryCount: 0, sourceCount: 0 }))).toBe('1 page opened')
    expect(searchTraceSummary(trace({ searches: [], openedPages: [page], openedPageCount: 3, searchCount: 0, queryCount: 0, sourceCount: 0 }))).toBe('3 pages opened')
  })

  it('summarizes the stored example', () => {
    const normalized = normalizeSearchTrace(stored({
      searches: [{ queries: ['a', 'b'], sources: [{ url: 'https://example.com/' }] }, { queries: ['c'], sources: [] }],
      query_count: 8,
      source_count: 48,
    }))
    expect(normalized && searchTraceSummary(normalized)).toBe('2 searches, 8 queries, 48 pages')
  })
})

describe('safeHttpUrl', () => {
  it('accepts http and https addresses', () => {
    expect(safeHttpUrl('https://example.com/a?b=1#c')).toBe('https://example.com/a?b=1#c')
    expect(safeHttpUrl(' HTTP://Example.COM ')).toBe('http://example.com/')
    expect(safeHttpUrl('https://example.com/a b')).toBe('https://example.com/a%20b')
  })

  it('rejects every other kind of address', () => {
    const values = [
      'javascript:alert(1)',
      'JAVASCRIPT:alert(1)',
      ' javascript:alert(1)',
      'java\nscript:alert(1)',
      'java\tscript:alert(1)',
      '\u0001javascript:alert(1)',
      'data:text/html,<script>alert(1)</script>',
      'vbscript:msgbox(1)',
      'file:///etc/passwd',
      'ftp://example.com/',
      'mailto:someone@example.com',
      '/relative/path',
      '//example.com/path',
      'example.com',
      'https://',
      '',
      '   ',
      `https://example.com/${'a'.repeat(SEARCH_TRACE_LIMITS.urlChars)}`,
      undefined,
      null,
      42,
      {},
      ['https://example.com/'],
    ]
    for (const value of values) expect(safeHttpUrl(value)).toBeNull()
  })

  it('drops a user name and password', () => {
    expect(safeHttpUrl('https://user:secret@example.com/path')).toBe('https://example.com/path')
    expect(safeHttpUrl('https://example.com@evil.test/')).toBe('https://evil.test/')
  })
})

describe('page labels', () => {
  it('shows a short address without scheme, www or fragment', () => {
    expect(shortenUrl('https://www.example.com/')).toBe('example.com')
    expect(shortenUrl('https://www.example.com/blog/post?id=2#top')).toBe('example.com/blog/post?id=2')
    expect(shortenUrl('https://example.com/?q=1')).toBe('example.com/?q=1')
    expect(shortenUrl('http://example.com:8080/a')).toBe('example.com:8080/a')
  })

  it('cuts long addresses', () => {
    const label = shortenUrl(`https://example.com/${'a'.repeat(200)}`)
    expect(label).toHaveLength(80)
    expect(label.endsWith('…')).toBe(true)
  })

  it('uses the title when there is one', () => {
    expect(searchTracePageLabel({ url: 'https://example.com/a', title: 'Uptime tools' })).toBe('Uptime tools')
    expect(searchTracePageLabel({ url: 'https://example.com/a', title: null })).toBe('example.com/a')
  })
})

describe('tracked site', () => {
  const hosts = trackedSiteHosts('https://www.example.com/pricing', 'example.com')

  it('reads the host from the tracked URL or domain', () => {
    expect(hosts).toEqual(['example.com'])
    expect(siteHost('https://WWW.Example.COM./path')).toBe('example.com')
    expect(siteHost('example.com')).toBe('example.com')
    expect(siteHost('www.example.com/path')).toBe('example.com')
    expect(siteHost('')).toBe('')
    expect(siteHost(null)).toBe('')
    expect(trackedSiteHosts('', null, undefined)).toEqual([])
  })

  it('matches the same host with or without www', () => {
    for (const url of ['https://example.com/', 'https://www.example.com/blog', 'http://EXAMPLE.com/x?y=1']) {
      expect(isTrackedSitePage(url, hosts)).toBe(true)
    }
  })

  it('does not count other subdomains or look-alike hosts', () => {
    const others = [
      'https://shop.example.com/',
      'https://www.shop.example.com/',
      'https://example.com.evil.test/',
      'https://notexample.com/',
      'https://evil.test/?site=example.com',
      'https://evil.test/example.com',
    ]
    for (const url of others) expect(isTrackedSitePage(url, hosts)).toBe(false)
  })

  it('matches a tracked subdomain exactly, not its parent', () => {
    const shop = trackedSiteHosts('https://shop.example.com/', '')
    expect(isTrackedSitePage('https://www.shop.example.com/a', shop)).toBe(true)
    expect(isTrackedSitePage('https://example.com/a', shop)).toBe(false)
  })

  it('matches nothing without a tracked site', () => {
    expect(isTrackedSitePage('https://example.com/', [])).toBe(false)
    expect(isTrackedSitePage('https://example.com/', trackedSiteHosts('', ''))).toBe(false)
  })
})
