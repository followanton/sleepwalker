// @vitest-environment node
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { applyConnectSrc, CONNECT_SRC_TOKEN, connectSrcOrigins } from './cspConnectSrc'

describe('CSP connect-src origins', () => {
  it('reduces configured URLs to unique origins', () => {
    expect(connectSrcOrigins([
      'http://127.0.0.1:54321',
      'https://engine.example.com/v1/',
      'https://engine.example.com/other',
      undefined,
      '',
      'http://[::1]:8002/mcp',
    ])).toEqual(['http://127.0.0.1:54321', 'https://engine.example.com', 'http://[::1]:8002'])
  })

  it('skips values that are not http(s) URLs', () => {
    expect(connectSrcOrigins(['javascript:alert(1)', 'not a url', "https://x.example.com/'; script-src *"]))
      .toEqual(['https://x.example.com'])
  })

  it('replaces the token only when there are origins', () => {
    const html = `<meta content="connect-src 'self' ${CONNECT_SRC_TOKEN}; form-action 'self'">`
    expect(applyConnectSrc(html, [])).toBe(html)
    expect(applyConnectSrc(html, ['http://localhost:8000', 'http://127.0.0.1:54321']))
      .toBe(`<meta content="connect-src 'self' http://localhost:8000 http://127.0.0.1:54321; form-action 'self'">`)
  })

  it('keeps the token in the connect-src directive of index.html', () => {
    const html = readFileSync(fileURLToPath(new URL('../../index.html', import.meta.url)), 'utf8')
    expect(html).toMatch(new RegExp(`connect-src 'self' ${CONNECT_SRC_TOKEN};`))
    expect(html).toContain('<script src="/config.js"></script>')
  })
})
