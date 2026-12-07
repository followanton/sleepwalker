import { createApp, defineComponent, h, nextTick, ref, type App } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import SearchTracePanel from './SearchTracePanel.vue'

let app: App | null = null

afterEach(() => {
  app?.unmount()
  app = null
  document.body.innerHTML = ''
})

function mountHost(component: Parameters<typeof createApp>[0], props?: Record<string, unknown>) {
  const host = document.createElement('div')
  document.body.append(host)
  app = createApp(component, props)
  app.mount(host)
  return host
}

function panelProps(trace: unknown, platformLabel = 'ChatGPT') {
  return { trace, platformLabel, trackedUrl: 'https://example.com/', trackedDomain: 'example.com' }
}

const chatgptTrace = {
  version: 1,
  status: 'reported',
  searches: [
    {
      queries: ['best open source uptime monitors', '<img src=x onerror="window.__traceXss = true">'],
      sources: [
        { url: 'https://www.example.com/uptime', title: 'Uptime tools' },
        { url: 'https://shop.example.com/deals' },
        { url: 'javascript:window.__traceXss = true', title: 'Run me' },
      ],
    },
    { queries: ['uptime kuma alternatives'], sources: [{ url: 'https://other.test/list?page=2', title: '<b>Other</b> list' }] },
  ],
  opened_pages: ['https://example.com/docs'],
  search_count: 2,
  query_count: 8,
  source_count: 48,
  sources_reported: true,
  truncated: false,
}

async function openPanel(host: HTMLElement) {
  host.querySelector<HTMLButtonElement>('.search-trace-toggle')?.click()
  await nextTick()
}

describe('SearchTracePanel', () => {
  it('renders nothing without a version 1 trace', () => {
    for (const trace of [undefined, null, 'reported', [], { version: 2, status: 'reported' }, { version: 1, status: 'unknown' }]) {
      const host = mountHost(SearchTracePanel, panelProps(trace))
      expect(host.textContent).toBe('')
      expect(host.querySelector('*')).toBeNull()
      app?.unmount()
      app = null
    }
  })

  it('starts closed with a one-line summary', () => {
    const host = mountHost(SearchTracePanel, panelProps(chatgptTrace))
    const toggle = host.querySelector('.search-trace-toggle')
    expect(toggle?.textContent).toContain('Searches: 2 searches, 8 queries, 48 pages')
    expect(toggle?.getAttribute('aria-expanded')).toBe('false')
    expect(host.querySelector('.search-trace-body')).toBeNull()
    expect(host.querySelectorAll('a')).toHaveLength(0)
  })

  it('opens to show each search as plain text and safe links', async () => {
    const host = mountHost(SearchTracePanel, panelProps(chatgptTrace))
    await openPanel(host)
    const toggle = host.querySelector('.search-trace-toggle')
    const body = host.querySelector('.search-trace-body')
    expect(toggle?.getAttribute('aria-expanded')).toBe('true')
    expect(body?.id).toBeTruthy()
    expect(toggle?.getAttribute('aria-controls')).toBe(body?.id)

    expect([...host.querySelectorAll('.search-trace-heading')].map(el => el.textContent)).toEqual(['Search 1', 'Search 2', 'Pages opened'])
    expect([...host.querySelectorAll('.search-trace-queries li')].map(li => li.textContent?.trim())).toEqual([
      'best open source uptime monitors',
      '<img src=x onerror="window.__traceXss = true">',
      'uptime kuma alternatives',
    ])
    // Trace text never becomes markup.
    expect(host.querySelector('img')).toBeNull()
    expect(host.querySelector('b')).toBeNull()
    expect((window as unknown as { __traceXss?: boolean }).__traceXss).toBeUndefined()

    const links = [...host.querySelectorAll<HTMLAnchorElement>('a')]
    expect(links.map(link => [link.textContent?.trim(), link.getAttribute('href')])).toEqual([
      ['Uptime tools', 'https://www.example.com/uptime'],
      ['shop.example.com/deals', 'https://shop.example.com/deals'],
      ['<b>Other</b> list', 'https://other.test/list?page=2'],
      ['example.com/docs', 'https://example.com/docs'],
    ])
    for (const link of links) {
      expect(link.target).toBe('_blank')
      expect(link.rel).toBe('noopener noreferrer nofollow')
    }
    expect(host.textContent).not.toContain('Run me')

    await openPanel(host)
    expect(host.querySelector('.search-trace-body')).toBeNull()
  })

  it('highlights pages on the tracked site only, with or without www', async () => {
    const host = mountHost(SearchTracePanel, panelProps(chatgptTrace))
    await openPanel(host)
    expect([...host.querySelectorAll('a mark.ac-highlight')].map(mark => mark.textContent)).toEqual(['Uptime tools', 'example.com/docs'])
  })

  it('says when pages were not reported and when lists were cut', async () => {
    const trace = {
      ...chatgptTrace,
      searches: [{ queries: ['uptime monitors', 'status pages'] }],
      opened_pages: [],
      search_count: 3,
      query_count: 2,
      source_count: 0,
      sources_reported: false,
      truncated: true,
    }
    const host = mountHost(SearchTracePanel, panelProps(trace))
    const toggle = host.querySelector('.search-trace-toggle')
    expect(toggle?.textContent).toContain('Searches: 3 searches, 2 queries')
    expect(toggle?.textContent).not.toContain('page')
    await openPanel(host)
    expect([...host.querySelectorAll('.search-trace-note')].map(note => note.textContent)).toEqual([
      'ChatGPT did not report the pages its searches returned.',
      'Some searches or pages are not shown. The counts include them.',
    ])
  })

  it.each([
    ['no_searches', 'Perplexity', 'No web search for this answer.'],
    ['not_reported', 'Grok', 'Grok searched the web but did not report its searches.'],
    ['off', 'Gemini', "Gemini search details are off. To record them, read Google's Gemini API terms, then set GEMINI_SEARCH_TRACE=true for the engine."],
  ])('shows one muted line for %s', (status, platformLabel, text) => {
    const host = mountHost(SearchTracePanel, panelProps({ version: 1, status }, platformLabel))
    expect([...host.querySelectorAll('.search-trace-muted')].map(line => line.textContent?.replace(/\s+/g, ' ').trim())).toEqual([text])
    expect(host.querySelector('button')).toBeNull()
  })

  it('starts closed again when the card shows another answer', async () => {
    const trace = ref<unknown>(chatgptTrace)
    const host = mountHost(defineComponent({ setup: () => () => h(SearchTracePanel, panelProps(trace.value)) }))
    await openPanel(host)
    expect(host.querySelector('.search-trace-body')).not.toBeNull()
    trace.value = { ...chatgptTrace, query_count: 9 }
    await nextTick()
    expect(host.querySelector('.search-trace-body')).toBeNull()
    expect(host.querySelector('.search-trace-toggle')?.textContent).toContain('9 queries')
  })

  it('keeps its own copy plain: no em dashes or exclamation marks', async () => {
    const copy: string[] = []
    const reported = mountHost(SearchTracePanel, panelProps({
      ...chatgptTrace,
      searches: [{ queries: ['uptime monitors'] }],
      sources_reported: false,
      truncated: true,
    }))
    await openPanel(reported)
    copy.push(reported.textContent || '')
    app?.unmount()
    for (const status of ['no_searches', 'not_reported', 'off']) {
      copy.push(mountHost(SearchTracePanel, panelProps({ version: 1, status })).textContent || '')
      app?.unmount()
    }
    app = null
    for (const text of copy) expect(text).not.toMatch(/[\u2013\u2014!]/)
  })
})
