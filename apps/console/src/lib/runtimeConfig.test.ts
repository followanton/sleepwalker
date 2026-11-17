import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  DEFAULT_DOCS_URL,
  docsLink,
  getMcpEndpointUrl,
  getMissingRequiredConfig,
  getRuntimeConfig,
  normalizeHttpUrl,
} from './runtimeConfig'

afterEach(() => {
  delete window.__SLEEPWALKER_CONFIG__
  vi.unstubAllEnvs()
})

describe('runtime config', () => {
  it('prefers window config over build-time variables', () => {
    vi.stubEnv('VITE_SUPABASE_URL', 'http://build.example.test:54321')
    vi.stubEnv('VITE_ENGINE_API_URL', 'http://build.example.test:8000')
    window.__SLEEPWALKER_CONFIG__ = {
      supabaseUrl: 'https://db.example.com/',
      engineApiUrl: 'https://engine.example.com//',
    }

    const config = getRuntimeConfig()
    expect(config.supabaseUrl).toBe('https://db.example.com')
    expect(config.engineApiUrl).toBe('https://engine.example.com')
  })

  it('falls back to build-time variables when a runtime value is empty or missing', () => {
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'build-anon-key')
    vi.stubEnv('VITE_ENGINE_API_URL', 'http://localhost:8000')
    window.__SLEEPWALKER_CONFIG__ = { supabaseAnonKey: '  ', engineApiUrl: undefined }

    const config = getRuntimeConfig()
    expect(config.supabaseAnonKey).toBe('build-anon-key')
    expect(config.engineApiUrl).toBe('http://localhost:8000')
  })

  it('ignores values that are not http(s) URLs', () => {
    const withCredentials = new URL('https://mcp.example.com/mcp')
    withCredentials.username = 'user'
    withCredentials.password = 'secret'
    window.__SLEEPWALKER_CONFIG__ = {
      supabaseUrl: 'javascript:alert(1)',
      engineApiUrl: 'ftp://engine.example.com',
      docsUrl: 'data:text/html,hi',
      mcpServerUrl: withCredentials.toString(),
    }

    const config = getRuntimeConfig()
    expect(config.supabaseUrl).toBe('')
    expect(config.engineApiUrl).toBe('')
    expect(config.mcpServerUrl).toBe('')
    expect(config.docsUrl).toBe(DEFAULT_DOCS_URL)
    expect(normalizeHttpUrl('not a url')).toBe('')
  })

  it('reports missing required settings by their environment names', () => {
    window.__SLEEPWALKER_CONFIG__ = { supabaseUrl: 'http://127.0.0.1:54321' }
    expect(getMissingRequiredConfig()).toEqual(['VITE_SUPABASE_ANON_KEY', 'VITE_ENGINE_API_URL'])
  })

  it('enables MCP write tools unless they are turned off', () => {
    expect(getRuntimeConfig().mcpEnableWriteTools).toBe(true)
    vi.stubEnv('VITE_MCP_ENABLE_WRITE_TOOLS', 'false')
    expect(getRuntimeConfig().mcpEnableWriteTools).toBe(false)
    window.__SLEEPWALKER_CONFIG__ = { mcpEnableWriteTools: true }
    expect(getRuntimeConfig().mcpEnableWriteTools).toBe(true)
    window.__SLEEPWALKER_CONFIG__ = { mcpEnableWriteTools: 'no' }
    expect(getRuntimeConfig().mcpEnableWriteTools).toBe(false)
  })

  it('uses the configured MCP URL and only infers one for a local engine', () => {
    window.__SLEEPWALKER_CONFIG__ = { engineApiUrl: 'http://localhost:8000' }
    expect(getMcpEndpointUrl()).toBe('http://localhost:8002/mcp')
    window.__SLEEPWALKER_CONFIG__ = { engineApiUrl: 'https://engine.example.com' }
    expect(getMcpEndpointUrl()).toBe('')
    window.__SLEEPWALKER_CONFIG__ = { engineApiUrl: 'https://engine.example.com', mcpServerUrl: 'https://mcp.example.com/mcp/' }
    expect(getMcpEndpointUrl()).toBe('https://mcp.example.com/mcp')
  })

  it('links to Markdown files in a GitHub source view', () => {
    expect(docsLink('mcp/setup.md')).toBe(`${DEFAULT_DOCS_URL}/mcp/setup.md`)
    expect(docsLink('api/index.md')).toBe(`${DEFAULT_DOCS_URL}/api/index.md`)
  })

  it('links to pages on a published docs site', () => {
    window.__SLEEPWALKER_CONFIG__ = { docsUrl: 'https://docs.example.com/' }
    expect(docsLink('mcp/setup.md')).toBe('https://docs.example.com/mcp/setup/')
    expect(docsLink('api/index.md')).toBe('https://docs.example.com/api/')
    expect(docsLink('index.md')).toBe('https://docs.example.com/')
  })
})
