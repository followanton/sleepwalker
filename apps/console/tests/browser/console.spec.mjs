import { test, expect } from '@playwright/test'

// Real Vue app and Supabase client, synthetic HTTP services. No hosted account.
async function services(page, onboardingVersion = 0, availableCredits = 1000000) {
  const user = { id: '11111111-1111-4111-8111-111111111111', email: 'browser@example.test', aud: 'authenticated', role: 'authenticated', app_metadata: {}, user_metadata: {} }
  const encode = value => Buffer.from(JSON.stringify(value)).toString('base64url')
  const token = `${encode({ alg: 'HS256', typ: 'JWT' })}.${encode({ sub: user.id, exp: Math.floor(Date.now() / 1000) + 3600, role: 'authenticated' })}.fixture`
  const state = { onboardingVersion, requests: [], unexpected: [], errors: [], keys: [], failSave: false }
  page.on('pageerror', error => state.errors.push(error.message))
  await page.route('**/*', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const method = request.method()
    const reply = json => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(json) })
    if (url.origin === 'http://127.0.0.1:4175') return route.continue()
    state.requests.push(`${method} ${url.pathname}`)
    if (url.origin === 'http://127.0.0.1:4177') {
      if (url.pathname === '/auth/v1/token') return reply({ access_token: token, refresh_token: 'fixture-refresh', token_type: 'bearer', expires_in: 3600, user })
      if (url.pathname === '/auth/v1/user') return reply(user)
      if (url.pathname === '/auth/v1/logout') return route.fulfill({ status: 204 })
      if (url.pathname === '/rest/v1/profiles') {
        expect(url.searchParams.get('id')).toBe(`eq.${user.id}`)
        if (method === 'PATCH' && state.failSave) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ message: 'Synthetic save failure' }) })
        if (method === 'PATCH') state.onboardingVersion = request.postDataJSON().onboarding_version
        else expect(method).toBe('GET')
        return reply({ id: user.id, email: user.email, onboarding_version: state.onboardingVersion, notify_email: true })
      }
      if (['/rest/v1/tests', '/rest/v1/runs', '/rest/v1/rpc/get_runs_dashboard'].includes(url.pathname)) return reply([])
    }
    if (url.origin === 'http://127.0.0.1:4176') {
      if (url.pathname === '/api/provider_health') return reply({ providers: {}, updated_at: new Date().toISOString() })
      expect(request.headers().authorization).toBe(`Bearer ${token}`)
      if (url.pathname === '/v1/usage') return reply({ credits: { available_credit_units: availableCredits, used_credit_units: 12 }, recent_usage_events: [], recent_credit_ledger: [], daily_usage: [] })
      if (url.pathname === '/v1/visibility/models') return reply({ platforms: { perplexity: [{ id: 'model-p', default: true }], openai: [{ id: 'model-o', default: true }] }, roles: {} })
      if (url.pathname === '/v1/activity') return reply({ items: [], has_more: false })
      if (url.pathname === '/v1/mcp/tokens') return reply({ tokens: [] })
      if (url.pathname === '/v1/api/keys') {
        if (method === 'POST') {
          const body = request.postDataJSON()
          expect(body.name).toBe('Browser fixture')
          expect(body.scopes).toContain('runs:read')
          const record = { id: 'key-fixture', name: body.name, scopes: body.scopes, key_prefix: 'sw_fixture', status: 'active' }
          state.keys.push(record)
          return reply({ key: 'sw_test_only_secret', key_record: record })
        }
        expect(method).toBe('GET')
        return reply({ keys: state.keys })
      }
    }
    // Unknown requests must fail the test, not silently receive empty success.
    state.unexpected.push(`${method} ${url.origin}${url.pathname}`)
    return route.abort('blockedbyclient')
  })
  return state
}

async function login(page) {
  await page.getByLabel('Email', { exact: true }).fill('browser@example.test')
  await page.getByLabel('Password', { exact: true }).fill('test-password-only')
  await page.locator('button[type="submit"]').click()
}

function healthy(state) {
  expect(state.unexpected).toEqual([])
  expect(state.errors).toEqual([])
}

async function onboardingGeometry(page) {
  return page.locator('.onboarding-page').evaluate(root => {
    const box = selector => {
      const element = root.querySelector(selector)
      if (!element) throw new Error(`Missing onboarding element: ${selector}`)
      const rect = element.getBoundingClientRect()
      const origin = root.getBoundingClientRect()
      return { x: rect.x - origin.x, y: rect.y - origin.y, width: rect.width, bottom: rect.bottom - origin.y }
    }
    return { width: root.getBoundingClientRect().width, overflow: root.scrollWidth > root.clientWidth + 1,
      heading: box('.step-heading'), content: box('.value-grid, .access-grid, .credit-balance'),
      actions: box('.onboarding-actions'), dots: box('.progress-dots-track') }
  })
}

test('new account sets up API access, reviews credits, and remembers completion', async ({ page }) => {
  const state = await services(page)
  await page.goto('/')
  await login(page)
  await expect(page.getByRole('heading', { name: 'AI visibility infrastructure for every workflow' })).toBeVisible()
  const geometry = [await onboardingGeometry(page)]
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  geometry.push(await onboardingGeometry(page))
  const back = page.getByRole('button', { name: 'Back', exact: true })
  const next = page.getByRole('button', { name: 'Next', exact: true })
  const backBox = await back.boundingBox()
  const nextBox = await next.boundingBox()
  expect(Math.abs(backBox.y - nextBox.y)).toBeLessThan(8)
  await page.getByRole('button', { name: /^API Create a scoped/ }).click()
  await expect(page).toHaveURL(/\/api$/)
  await page.getByPlaceholder('Key name').fill('Browser fixture')
  await page.getByRole('button', { name: 'Generate', exact: true }).click()
  await expect(page.getByText('sw_test_only_secret', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Back to setup' }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Your credit balance' })).toBeVisible()
  geometry.push(await onboardingGeometry(page))
  for (const layout of geometry) {
    expect(layout.overflow).toBe(false)
    expect(Math.abs(layout.dots.x + layout.dots.width / 2 - layout.width / 2)).toBeLessThan(1)
    for (const slot of ['heading', 'content', 'actions', 'dots']) {
      expect(Math.abs(layout[slot].y - geometry[0][slot].y), `${slot} moved between steps`).toBeLessThan(1)
    }
    expect(layout.content.bottom).toBeLessThanOrEqual(layout.actions.y)
  }
  await expect(page.locator('.credit-balance')).toContainText('Unlimited')
  await expect(page.getByRole('button', { name: /add credits/i })).toHaveCount(0)
  await page.getByRole('button', { name: 'Get started', exact: true }).click()
  await expect(page.locator('.onboarding-page')).toHaveCount(0)
  expect(state.onboardingVersion).toBe(1)
  expect(state.requests.some(request => request.includes('/functions/v1/') || request.includes('/rest/v1/usage'))).toBe(false)
  await page.reload()
  await expect(page.locator('.auth-screen')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Content Intelligence', exact: true })).toBeVisible()
  await expect(page.locator('.onboarding-page')).toHaveCount(0)
  await page.goto('/api')
  await expect(page.getByText('Browser fixture', { exact: true })).toBeVisible()
  await expect(page.getByText('sw_test_only_secret', { exact: true })).toHaveCount(0)
  healthy(state)
})

test('private URL requires login; logout and Back cannot recover the displayed key', async ({ page }) => {
  const state = await services(page, 1)
  await page.goto('/api')
  await expect(page.getByLabel('Email', { exact: true })).toBeVisible()
  expect(state.requests.some(request => request.includes('/v1/api/keys'))).toBe(false)
  await login(page)
  await expect(page.getByRole('heading', { name: 'API', exact: true })).toBeVisible()
  await page.getByPlaceholder('Key name').fill('Browser fixture')
  await page.getByRole('button', { name: 'Generate', exact: true }).click()
  await expect(page.getByText('sw_test_only_secret', { exact: true })).toBeVisible()
  await page.getByRole('navigation').getByRole('button', { name: 'Activity logs', exact: true }).click()
  await expect(page).toHaveURL(/\/activity$/)
  await page.goBack()
  await expect(page.getByRole('heading', { name: 'API', exact: true })).toBeVisible()
  await page.goForward()
  await expect(page).toHaveURL(/\/activity$/)
  await page.locator('.user-menu > button').click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByLabel('Email', { exact: true })).toBeVisible()
  const afterLogout = state.requests.filter(request => request.includes('/v1/api/keys')).length
  await page.goBack()
  await expect(page.getByLabel('Email', { exact: true })).toBeVisible()
  await expect(page.getByText('sw_test_only_secret', { exact: true })).toHaveCount(0)
  await page.goto('/api')
  await expect(page.getByLabel('Email', { exact: true })).toBeVisible()
  await expect(page.getByText('sw_test_only_secret', { exact: true })).toHaveCount(0)
  expect(state.requests.filter(request => request.includes('/v1/api/keys')).length).toBe(afterLogout)
  healthy(state)
})

test('failed onboarding save stays visible and can be retried', async ({ page }) => {
  const state = await services(page)
  await page.goto('/')
  await login(page)
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  state.failSave = true
  await page.getByRole('button', { name: 'Get started', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Could not save onboarding progress')
  await expect(page.getByRole('heading', { name: 'Your credit balance' })).toBeVisible()
  expect(state.onboardingVersion).toBe(0)
  state.failSave = false
  await page.getByRole('button', { name: 'Get started', exact: true }).click()
  await expect(page.locator('.onboarding-page')).toHaveCount(0)
  expect(state.onboardingVersion).toBe(1)
  healthy(state)
})

test('usage page shows the balance and offers no purchase', async ({ page }) => {
  const state = await services(page, 1, 4200)
  await page.goto('/usage')
  await login(page)
  await expect(page.getByRole('heading', { name: 'Usage', exact: true })).toBeVisible()
  await expect(page.locator('.usage-metric-card')).toContainText('4,200')
  await expect(page.getByRole('button', { name: /add credits|checkout|buy/i })).toHaveCount(0)
  const creditsLink = page.getByRole('link', { name: 'How credits work' })
  await expect(creditsLink).toHaveAttribute('href', /self-hosting\/credits/)
  expect(state.requests.some(request => request.includes('/functions/v1/') || request.includes('/rest/v1/usage'))).toBe(false)
  healthy(state)
})
