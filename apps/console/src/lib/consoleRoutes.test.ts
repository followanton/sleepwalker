import { describe, expect, it } from 'vitest'
import {
  isPublicLoggedOutRoute,
  parseConsoleRoute,
  pathForConsoleView,
  pathForNewTest,
  pathForResult,
} from './consoleRoutes'

describe('console routes', () => {
  it('maps only the supported exact paths', () => {
    expect(parseConsoleRoute('/activity')).toEqual({ kind: 'view', path: '/activity', view: 'activity_logs' })
    expect(parseConsoleRoute('/usage/')).toEqual({ kind: 'view', path: '/usage', view: 'usage' })
    expect(parseConsoleRoute('/billing')).toEqual({ kind: 'unknown', path: '/' })
    expect(parseConsoleRoute('/new/visibility')).toEqual({ kind: 'new', path: '/new/visibility', testType: 'ai_citations' })
    expect(parseConsoleRoute('/results/content')).toEqual({ kind: 'result', path: '/results/content', resultType: 'content' })
    expect(parseConsoleRoute('/tests/00000000-0000-0000-0000-000000000000')).toEqual({ kind: 'unknown', path: '/' })
    expect(parseConsoleRoute('/results/content/anything')).toEqual({ kind: 'unknown', path: '/' })
    expect(parseConsoleRoute('/results%2Fcontent')).toEqual({ kind: 'unknown', path: '/' })
    expect(parseConsoleRoute('/RESULTS/content')).toEqual({ kind: 'unknown', path: '/' })
    expect(parseConsoleRoute('//results/content')).toEqual({ kind: 'unknown', path: '/' })
  })

  it('serializes views, create flows, and generic result pages', () => {
    expect(pathForConsoleView('docs')).toBe('/docs')
    expect(pathForNewTest('content_intelligence')).toBe('/new/content')
    expect(pathForResult('visibility')).toBe('/results/visibility')
    expect(pathForConsoleView('usage')).toBe('/usage')
  })

  it('allows logged-out navigation only for non-result supported routes', () => {
    expect(isPublicLoggedOutRoute(parseConsoleRoute('/docs'))).toBe(true)
    expect(isPublicLoggedOutRoute(parseConsoleRoute('/new/content'))).toBe(true)
    expect(isPublicLoggedOutRoute(parseConsoleRoute('/results/content'))).toBe(false)
    expect(isPublicLoggedOutRoute(parseConsoleRoute('/random'))).toBe(false)
  })
})
