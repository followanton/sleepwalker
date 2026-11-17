import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import InfrastructureOnboarding from './InfrastructureOnboarding.vue'
import { DEFAULT_DOCS_URL } from '@/lib/runtimeConfig'

let unmount: (() => void) | null = null

afterEach(() => {
  unmount?.()
  unmount = null
  document.body.innerHTML = ''
})

function mountOnboarding(options: {
  hasApiKey?: boolean
  hasMcpConnection?: boolean
  onOpenView?: (view: string) => void
  onComplete?: () => void
} = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(InfrastructureOnboarding, {
    creditsLabel: '10',
    hasApiKey: options.hasApiKey ?? false,
    hasMcpConnection: options.hasMcpConnection ?? false,
    onOpenView: options.onOpenView,
    onComplete: options.onComplete,
  })
  app.mount(host)
  unmount = () => app.unmount()
  return host
}

async function clickButton(host: HTMLElement, label: string) {
  const button = [...host.querySelectorAll('button')]
    .find(candidate => candidate.textContent?.includes(label))
  if (!button) throw new Error(`Button not found: ${label}`)
  button.click()
  await nextTick()
}

describe('InfrastructureOnboarding', () => {
  it('separates AI Visibility model selection from Content Intelligence', () => {
    const host = mountOnboarding()

    expect(host.textContent).toContain('Run AI Visibility checks with the models you choose.')
    expect(host.textContent).toContain('Analyze page content with Content Intelligence.')
    expect(host.textContent).toContain('MCP, API, CLI or the console.')
    expect(host.querySelector('.progress-dots-track')).not.toBeNull()
  })

  it('opens an existing setup page and reflects configured credentials', async () => {
    const onOpenView = vi.fn()
    const host = mountOnboarding({ hasApiKey: true, onOpenView })

    await clickButton(host, 'Next')
    expect(host.textContent).toContain('Choose where to start')
    expect(host.textContent).toContain('Key ready')

    await clickButton(host, 'API')
    expect(onOpenView).toHaveBeenCalledWith('api_access')
  })

  it('shows the balance, explains credits and finishes without a purchase step', async () => {
    const onComplete = vi.fn()
    const host = mountOnboarding({ onComplete })

    await clickButton(host, 'Next')
    await clickButton(host, 'Next')

    expect(host.textContent).toContain('10credits available')
    expect(host.textContent).toContain("Every AI Visibility model has its own credit rate. Each prompt uses the selected model's rate.")
    expect(host.textContent).toContain('An administrator can grant more credits.')
    expect(host.textContent).not.toMatch(/€|top-up|pricing/i)
    const docsLink = host.querySelector<HTMLAnchorElement>('.credit-details a')
    expect(docsLink?.href).toBe(`${DEFAULT_DOCS_URL}/self-hosting/credits.md`)
    expect(docsLink?.target).toBe('_blank')
    expect(docsLink?.rel).toBe('noopener noreferrer')
    expect([...host.querySelectorAll('button')].some(button => /add credits/i.test(button.textContent || ''))).toBe(false)
    await clickButton(host, 'Get started')
    expect(onComplete).toHaveBeenCalledOnce()
  })
})
