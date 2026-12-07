import { createApp, nextTick, type App as VueApp } from 'vue'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { getUserSessionSnapshot } from '@/lib/sessionState'
import { DB_PROFILE_COLUMNS } from '@/lib/supabase'
import { clearAccessCredentials } from '@/composables/useAccessCredentials'
import { clearUsageSummary } from '@/composables/useUsageSummary'
import { clearVisibilityPlatforms } from '@/composables/useVisibilityPlatforms'

const mocks = vi.hoisted(() => ({
  getSession: vi.fn(),
  query: vi.fn(),
  engine: vi.fn(),
  listener: null as null | ((event: string, session: any) => void),
}))

vi.mock('@/lib/supabase', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/supabase')>()
  return {
    ...actual,
    supabaseAuth: { auth: {
      getSession: mocks.getSession,
      onAuthStateChange: (listener: typeof mocks.listener) => {
        mocks.listener = listener
        return { data: { subscription: { unsubscribe: () => { mocks.listener = null } } } }
      },
      signOut: async () => { mocks.listener?.('SIGNED_OUT', null) },
    } },
    supabaseDb: {
      from: (table: string) => {
        const request = { table, filters: {} as Record<string, unknown>, single: false, method: 'select', payload: undefined as unknown, columns: undefined as string | undefined }
        const query = {
          select: (columns?: string) => { request.columns = columns; return query },
          eq: (key: string, value: unknown) => { request.filters[key] = value; return query },
          in: () => query,
          gte: () => query,
          order: () => query,
          limit: () => query,
          update: (payload: unknown) => { request.method = 'update'; request.payload = payload; return query },
          insert: (payload: unknown) => { request.method = 'insert'; request.payload = payload; return query },
          delete: () => { request.method = 'delete'; return query },
          single: () => { request.single = true; return query },
          then: (resolve: any, reject: any) => Promise.resolve(mocks.query(request)).then(resolve, reject),
        }
        return query
      },
      rpc: async () => ({ data: [], error: null }),
    },
  }
})
vi.mock('@/lib/engineApi', () => ({ fetchEngineJson: mocks.engine, getEngineApiBase: () => 'http://engine.test', isEngineApiConfigured: () => true }))
vi.mock('@/components/WelcomeScreen.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/CreateForm.vue', () => ({ default: { template: '<div />', methods: { setTestType() {}, reset() {}, showSubmitError() {} } } }))
vi.mock('@/components/sidebar/Sidebar.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/TestView/TestHeader.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/console/ActivityLogs.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/console/UsagePanel.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/access/McpAccessPanel.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/access/ApiAccessPanel.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/access/CliAccessPanel.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/docs/DocsPanel.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/AuthScreen.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/components/UserMenu.vue', () => ({ default: { template: '<div />' } }))

let App: typeof import('./App.vue')['default']
let app: VueApp | null = null
const originalScrollTo = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTo')
const account = (id: string) => ({ user: { id, email: `${id}@example.test` }, access_token: `test-${id}` })
const saved = (id = 'saved-a', type = 'ai_citations') => ({
  id, name: id, user_id: 'user-a', test_type: type, url: 'https://example.test',
  status: 'completed', last_run: '2026-09-06T10:00:00Z', created_at: '2026-09-06T09:00:00Z',
})
const infrastructure = { kind: 'visibility_run', run_id: 'infra-a', url: 'https://example.test', status: 'completed', created_at: '2026-09-06T10:00:00Z' }
const result = { ...infrastructure, ca_result: { results: [] }, probes: [] }

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function defaultQuery(request: { table: string; filters: Record<string, unknown>; single: boolean; method: string }) {
  if (request.table === 'profiles') return { data: { id: request.filters.id, onboarding_version: 1 }, error: null }
  if (request.table === 'tests') {
    // The console relies on Supabase RLS; simulate its account-specific rows.
    const owner = getUserSessionSnapshot()?.userId
    if (owner !== 'user-a' && owner !== 'user-b') throw new Error('Missing account session')
    return { data: [{ ...saved(owner === 'user-a' ? 'saved-a' : 'saved-b'), user_id: owner }], error: null }
  }
  if (request.table === 'runs') {
    const row = { id: 'run-a', url: 'https://example.test', status: 'completed', created_at: '2026-09-06T10:00:00Z', ca_result: { results: [] } }
    return { data: request.single ? row : [row], error: null }
  }
  throw new Error(`Unexpected table: ${request.table}`)
}

beforeAll(async () => {
  Object.defineProperty(Element.prototype, 'scrollTo', { configurable: true, value: vi.fn() })
  vi.stubEnv('VITE_SUPABASE_URL', 'http://supabase.test')
  vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'test-public-key')
  vi.stubEnv('VITE_ENGINE_API_URL', 'http://engine.test')
  App = (await import('./App.vue')).default
})
afterAll(() => {
  vi.unstubAllEnvs()
  if (originalScrollTo) Object.defineProperty(Element.prototype, 'scrollTo', originalScrollTo)
  else Reflect.deleteProperty(Element.prototype, 'scrollTo')
})
beforeEach(() => {
  mocks.getSession.mockResolvedValue({ data: { session: account('user-a') } })
  mocks.query.mockImplementation(defaultQuery)
  mocks.engine.mockImplementation(async (path: string) => {
    if (path.startsWith('/v1/usage')) return { credits: { available_credit_units: 100 }, recent_usage_events: [] }
    if (path === '/v1/visibility/models') return { platforms: { openai: [{ id: 'model-a' }], perplexity: [{ id: 'model-b' }] }, roles: {} }
    if (path === '/v1/api/keys') return { keys: [] }
    if (path === '/v1/mcp/tokens') return { tokens: [] }
    if (path.startsWith('/v1/visibility/runs/')) return result
    throw new Error(`Unexpected engine request: ${path}`)
  })
  vi.stubGlobal('fetch', vi.fn(() => { throw new Error('Network is disabled in navigation tests') }))
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  window.history.replaceState(null, '', '/')
})
afterEach(() => {
  app?.unmount()
  app = null
  clearAccessCredentials()
  clearUsageSummary()
  clearVisibilityPlatforms()
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

async function mount(path = '/', waitForLoad = true) {
  window.history.replaceState(null, '', path)
  const host = document.createElement('div')
  document.body.append(host)
  app = createApp(App)
  app.mount(host)
  // App's actual setup handlers are exercised while unrelated heavy children are stubbed.
  const state = (app as any)._instance.setupState
  if (waitForLoad) await vi.waitFor(() => expect(state.isInitialLoading).toBe(false))
  return state
}

describe('console navigation and session integration', () => {
  it.each(['content_intelligence', 'ai_citations'] as const)('keeps the %s wizard open after an old result arrives', async type => {
    const s = await mount('/activity')
    const pending = deferred<any>()
    mocks.engine.mockReturnValueOnce(pending.promise)
    const request = s.selectInfrastructureRun(infrastructure)
    s.openCreateFormWithType(type)
    pending.resolve(result)
    await request
    expect(s.showCreateForm).toBe(true)
    expect(s.selectedTest).toBeNull()
    expect(location.pathname).toBe(type === 'ai_citations' ? '/new/visibility' : '/new/content')
  })

  it('keeps the newly selected saved result when a previous infrastructure request finishes', async () => {
    const s = await mount('/activity')
    const pending = deferred<any>()
    mocks.engine.mockReturnValueOnce(pending.promise)
    const request = s.selectInfrastructureRun(infrastructure)
    s.selectTest(s.tests[0])
    pending.resolve(result)
    await request
    expect(s.selectedTest.id).toBe('saved-a')
    expect(location.pathname).toBe('/results/visibility')
  })

  it('does not let a failed obsolete result redirect the current page', async () => {
    const s = await mount('/activity')
    const pending = deferred<any>()
    mocks.engine.mockReturnValueOnce(pending.promise)
    const request = s.selectInfrastructureRun(infrastructure)
    s.selectConsoleView('api_access')
    pending.reject(new Error('Old request failed'))
    await request
    expect(s.activeView).toBe('api_access')
    expect(location.pathname).toBe('/api')
    expect(s.showNotification).toBe(false)
  })

  it('adds user-selected results to history while a Forward restoration is pending', async () => {
    const s = await mount('/activity')
    await s.selectInfrastructureRun(infrastructure)
    const pending = deferred<any>()
    mocks.engine.mockReturnValueOnce(pending.promise)
    const restoration = s.applyCurrentConsoleRoute()
    s.selectConsoleView('console')
    s.selectTest(s.tests[0])
    expect(location.pathname).toBe('/results/visibility')
    expect(history.state.kind).toBe('result')
    pending.resolve(result)
    await restoration
    expect(s.selectedTest.id).toBe('saved-a')
  })

  it('does not fetch fabricated or expired result history', async () => {
    const s = await mount()
    const callsBefore = mocks.engine.mock.calls.length
    history.replaceState({ marker: 'sleepwalker-console-v1', kind: 'result', sessionNonce: 'fake', resultKey: 'fake' }, '', '/results/visibility')
    await s.applyCurrentConsoleRoute()
    expect(location.pathname).toBe('/')
    expect(mocks.engine.mock.calls.length).toBe(callsBefore)
  })

  it('treats a stale session loader as a no-op, including onboarding load flags', async () => {
    const s = await mount()
    await s.loadTests({ userId: 'old-user', generation: -1 })
    expect(s.tests.map((test: any) => test.id)).toEqual(['saved-a'])
    expect(s.testsLoaded).toBe(true)
    expect(s.testsLoadError).toBe('')
  })

  it('ignores an old sign-in continuation after the next account has loaded', async () => {
    mocks.getSession.mockResolvedValue({ data: { session: null } })
    const s = await mount()
    const profileA = deferred<any>()
    mocks.query.mockImplementation(request => request.table === 'profiles' && request.filters.id === 'user-a' ? profileA.promise : defaultQuery(request))
    mocks.listener?.('SIGNED_IN', account('user-a'))
    await vi.waitFor(() => expect(mocks.query).toHaveBeenCalled())
    mocks.listener?.('SIGNED_IN', account('user-b'))
    await vi.waitFor(() => expect(s.isInitialLoading).toBe(false))
    expect(s.currentUser.id).toBe('user-b')
    expect(s.tests.map((row: any) => row.id)).toEqual(['saved-b'])
    profileA.resolve({ data: { id: 'user-a', onboarding_version: 0 }, error: null })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(s.tests.map((row: any) => row.id)).toEqual(['saved-b'])
    expect(s.userProfile.id).toBe('user-b')
    expect(s.testsLoaded).toBe(true)
  })

  it('preserves onboarding error handling when tests fail to load', async () => {
    mocks.query.mockImplementation(request => {
      if (request.table === 'profiles') return { data: { id: 'user-a', onboarding_version: 0 }, error: null }
      if (request.table === 'tests') return { data: null, error: { message: 'Offline' } }
      return defaultQuery(request)
    })
    const s = await mount()
    expect(s.showInfrastructureOnboarding).toBe(false)
    expect(s.showWorkspaceLoadError).toBe(true)
    expect(s.testsLoaded).toBe(false)
    expect(s.testsLoadError).toContain('Could not load saved tests')
  })

  it('keeps onboarding available through setup-page navigation and completion', async () => {
    mocks.query.mockImplementation(request => {
      if (request.table === 'profiles') return { data: { id: 'user-a', onboarding_version: request.method === 'update' ? 1 : 0 }, error: null }
      if (request.table === 'tests') return { data: [], error: null }
      return defaultQuery(request)
    })
    const s = await mount()
    expect(s.showInfrastructureOnboarding).toBe(true)
    s.openOnboardingSetupView('api_access')
    await nextTick()
    expect(location.pathname).toBe('/api')
    expect(s.showOnboardingReturn).toBe(true)
    s.returnToOnboarding()
    expect(location.pathname).toBe('/')
    await s.completeOnboarding()
    expect(s.showInfrastructureOnboarding).toBe(false)
  })

  it('rejects a previous account onboarding completion instead of changing the next account', async () => {
    const s = await mount()
    const pending = deferred<any>()
    mocks.query.mockImplementationOnce(() => pending.promise)
    const completion = s.completeOnboarding()
    const assertion = expect(completion).rejects.toThrow('Your account changed')
    mocks.listener?.('SIGNED_IN', account('user-b'))
    await vi.waitFor(() => expect(s.userProfile?.id).toBe('user-b'))
    pending.resolve({ data: { onboarding_version: 1 }, error: null })
    await assertion
    expect(s.userProfile.id).toBe('user-b')
    expect(s.onboardingSaveError).toBe('')
  })

  it('clears result history and in-flight results on logout', async () => {
    const s = await mount()
    const pending = deferred<any>()
    mocks.engine.mockReturnValueOnce(pending.promise)
    const request = s.selectInfrastructureRun(infrastructure)
    const oldHistory = history.state
    await s.handleLogout()
    pending.resolve(result)
    await request
    history.replaceState(oldHistory, '', '/results/visibility')
    await s.applyCurrentConsoleRoute()
    expect(getUserSessionSnapshot()).toBeNull()
    expect(s.selectedTest).toBeNull()
    expect(s.tests).toEqual([])
    expect(location.pathname).toBe('/')
  })

  it('clears the old workspace when password recovery changes the account', async () => {
    const s = await mount()
    s.selectTest(s.tests[0])
    s.newPassword = 'old unsaved password'
    mocks.listener?.('PASSWORD_RECOVERY', account('user-b'))
    expect(s.currentUser.id).toBe('user-b')
    expect(s.userProfile).toBeNull()
    expect(s.tests).toEqual([])
    expect(s.selectedTest).toBeNull()
    expect(s.newPassword).toBe('')
    expect(s.showPasswordResetModal).toBe(true)
  })

  it('does not overwrite a newer load when revisiting the same saved test', async () => {
    const s = await mount()
    const oldRun = deferred<any>()
    mocks.query.mockImplementationOnce(() => oldRun.promise)
    s.selectTest(s.tests[0])
    await nextTick()
    s.selectConsoleView('console')
    await nextTick()
    s.selectTest(s.tests[0])
    await vi.waitFor(() => expect(s.testResult?.timestamp).toBe('2026-09-06T10:00:00Z'))
    oldRun.resolve({ data: { status: 'completed', url: 'https://example.test', created_at: '2020-01-01T00:00:00Z', ca_result: { results: [] } }, error: null })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(s.testResult.timestamp).toBe('2026-09-06T10:00:00Z')
  })

  it.each(['content_intelligence', 'ai_citations'] as const)('keeps %s creation and reruns on the same private result route', async type => {
    const s = await mount()
    const path = type === 'ai_citations' ? '/results/visibility' : '/results/content'
    const created = { ...saved('created-test', type), status: 'idle', last_run: null }
    mocks.query.mockImplementation(request => request.table === 'tests' && request.method === 'insert'
      ? { data: created, error: null } : defaultQuery(request))
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({
      status: 'completed', url: 'https://example.test', timestamp: '2026-09-06T11:00:00Z',
      overall_score: 75, overall_band: 'good', ca_result: { results: [] },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    s.openCreateFormWithType(type)
    await s.handleFormSubmit({ testType: type, testName: 'Created test', url: 'https://example.test', scheduleMode: 'manual' })
    expect(location.pathname).toBe(path)
    expect(s.selectedTest.status).toBe('completed')
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('http://engine.test/v1/tests/created-test/run')
    const resultHistory = history.state
    await s.runTest(s.selectedTest)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(history.state).toEqual(resultHistory)
    await s.deleteTest('created-test')
    expect(s.showCreateForm).toBe(true)
    history.replaceState(resultHistory, '', path)
    await s.applyCurrentConsoleRoute()
    expect(location.pathname).toBe('/')
    expect(s.selectedTest).toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('reads credits from the engine and never touches the removed usage table', async () => {
    const s = await mount()
    await vi.waitFor(() => expect(s.creditAmountLabel).toBe('100'))
    const tables = mocks.query.mock.calls.map(([request]) => request.table)
    expect(tables).toContain('profiles')
    expect(tables).not.toContain('usage')
  })

  it('reads only the profile columns a signed-in user may see', async () => {
    await mount()
    const profileReads = () => mocks.query.mock.calls
      .map(([request]) => request)
      .filter(request => request.table === 'profiles' && request.method === 'select')
    await vi.waitFor(() => expect(profileReads().length).toBeGreaterThan(0))
    for (const request of profileReads()) {
      // The database refuses select=* on profiles: the suspension fields are private.
      expect(request.columns).toBe(DB_PROFILE_COLUMNS)
      expect(request.columns).not.toContain('*')
      expect(request.columns).not.toMatch(/suspended/)
    }
  })

  it('shows very large credit grants as unlimited', async () => {
    mocks.engine.mockImplementation(async (path: string) => {
      if (path.startsWith('/v1/usage')) return { credits: { available_credit_units: '1000000.00' }, recent_usage_events: [] }
      if (path === '/v1/visibility/models') return { platforms: {}, roles: {} }
      if (path === '/v1/api/keys') return { keys: [] }
      if (path === '/v1/mcp/tokens') return { tokens: [] }
      throw new Error(`Unexpected engine request: ${path}`)
    })
    const s = await mount()
    await vi.waitFor(() => expect(s.creditAmountLabel).toBe('Unlimited'))
  })

  it('explains the saved test limit when the database rejects a new test', async () => {
    const s = await mount()
    mocks.query.mockImplementation(request => request.table === 'tests' && request.method === 'insert'
      ? { data: null, error: { code: 'P0001', message: 'saved test limit reached', details: null, hint: null } }
      : defaultQuery(request))
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    s.openCreateFormWithType('ai_citations')
    await s.handleFormSubmit({ testType: 'ai_citations', testName: 'Limit test', url: 'https://example.test', scheduleMode: 'manual' })
    expect(s.showNotification).toBe(true)
    expect(s.notificationMessage).toContain('saved test limit')
    expect(s.showCreateForm).toBe(true)
    expect(s.tests.map((test: any) => test.id)).toEqual(['saved-a'])
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('only shows AI platforms that the engine lists in its model catalog', async () => {
    const s = await mount()
    await vi.waitFor(() => expect(s.footerProviderPlatforms).toEqual(['perplexity', 'openai']))
    expect(mocks.engine).toHaveBeenCalledWith('/v1/visibility/models')
  })

  it('shows the web searches under each AI Visibility answer that did not fail', async () => {
    const trace = {
      version: 1, status: 'reported', opened_pages: [], search_count: 1, query_count: 1, source_count: 2, sources_reported: true, truncated: false,
      searches: [{ queries: ['uptime monitors'], sources: [{ url: 'https://www.example.test/uptime', title: 'Uptime' }, { url: 'https://shop.example.test/' }] }],
    }
    const answer = (platform: string, extra: Record<string, unknown> = {}) => ({
      platform, prompt: `${platform} prompt`, response_text: 'An answer.', citations: ['https://example.test/'], mentioned: false, search_trace: trace, ...extra,
    })
    const run = { ...result, ca_result: {
      brand_name: 'Example', url: 'https://example.test', domain: 'example.test',
      summary: { mention_rate: 0, mentioned_count: 0, total_prompts: 4 },
      results: [
        answer('perplexity', { search_trace: { version: 1, status: 'no_searches' } }),
        answer('openai'),
        answer('grok', { search_trace: { version: 1, status: 'not_reported' } }),
        answer('gemini', { search_trace: { version: 1, status: 'off' } }),
        answer('gemini', { response_text: '', error: 'Upstream error' }),
      ],
    } }
    const s = await mount('/activity')
    mocks.engine.mockResolvedValueOnce(run)
    await s.selectInfrastructureRun(infrastructure)
    await nextTick()
    const panels = () => [...document.querySelectorAll('.ac-result-body .search-trace')]
    // One panel per platform section; the failed Gemini answer has none.
    expect(panels().map(panel => panel.textContent?.replace('▾', '').replace(/\s+/g, ' ').trim())).toEqual([
      'No web search for this answer.',
      'Searches: 1 search, 1 query, 2 pages',
      'Grok searched the web but did not report its searches.',
      "Gemini search details are off. To record them, read Google's Gemini API terms, then set GEMINI_SEARCH_TRACE=true for the engine.",
    ])
    expect(document.querySelectorAll('.ac-result-body .ac-error-card')).toHaveLength(1)
    document.querySelector<HTMLButtonElement>('.search-trace-toggle')?.click()
    await nextTick()
    expect([...document.querySelectorAll('.search-trace mark.ac-highlight')].map(mark => mark.textContent)).toEqual(['Uptime'])
    s.acPlatformView = 'openai'
    await nextTick()
    expect(panels().map(panel => panel.querySelector('.search-trace-summary')?.textContent)).toEqual(['1 search, 1 query, 2 pages'])
  })

  it('keeps every platform visible when the model catalog cannot be loaded', async () => {
    mocks.engine.mockImplementation(async (path: string) => {
      if (path.startsWith('/v1/usage')) return { credits: { available_credit_units: 100 }, recent_usage_events: [] }
      if (path === '/v1/api/keys') return { keys: [] }
      if (path === '/v1/mcp/tokens') return { tokens: [] }
      throw new Error(`Engine unavailable: ${path}`)
    })
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const s = await mount()
    expect(s.footerProviderPlatforms).toEqual(['perplexity', 'openai', 'grok', 'gemini'])
  })

  it('shows a configuration message instead of signing in when settings are missing', async () => {
    vi.stubEnv('VITE_ENGINE_API_URL', '')
    vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      const s = await mount()
      expect(s.missingConfig).toEqual(['VITE_ENGINE_API_URL'])
      expect(document.body.textContent).toContain('Console is not configured')
      expect(document.body.textContent).toContain('VITE_ENGINE_API_URL')
      expect(mocks.getSession).not.toHaveBeenCalled()
    } finally {
      vi.stubEnv('VITE_ENGINE_API_URL', 'http://engine.test')
    }
  })
})
