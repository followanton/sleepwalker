export type RoutableConsoleView =
  | 'console'
  | 'activity_logs'
  | 'usage'
  | 'mcp_access'
  | 'api_access'
  | 'cli_access'
  | 'docs'

export type ConsoleResultType = 'content' | 'visibility'

export type ParsedConsoleRoute =
  | { kind: 'view'; path: string; view: RoutableConsoleView }
  | { kind: 'new'; path: string; testType: 'content_intelligence' | 'ai_citations' }
  | { kind: 'result'; path: string; resultType: ConsoleResultType }
  | { kind: 'unknown'; path: '/' }

const VIEW_BY_PATH: Readonly<Record<string, RoutableConsoleView>> = {
  '/': 'console',
  '/activity': 'activity_logs',
  '/usage': 'usage',
  '/mcp': 'mcp_access',
  '/api': 'api_access',
  '/cli': 'cli_access',
  '/docs': 'docs',
}

const PATH_BY_VIEW: Readonly<Record<RoutableConsoleView, string>> = {
  console: '/',
  activity_logs: '/activity',
  usage: '/usage',
  mcp_access: '/mcp',
  api_access: '/api',
  cli_access: '/cli',
  docs: '/docs',
}

export function normalizeConsolePath(pathname: string): string {
  if (!pathname || pathname === '/') return '/'
  return pathname.endsWith('/') ? pathname.slice(0, -1) : pathname
}

export function parseConsoleRoute(pathname: string): ParsedConsoleRoute {
  const path = normalizeConsolePath(pathname)
  const view = VIEW_BY_PATH[path]
  if (view) return { kind: 'view', path, view }
  if (path === '/new/content') return { kind: 'new', path, testType: 'content_intelligence' }
  if (path === '/new/visibility') return { kind: 'new', path, testType: 'ai_citations' }
  if (path === '/results/content') return { kind: 'result', path, resultType: 'content' }
  if (path === '/results/visibility') return { kind: 'result', path, resultType: 'visibility' }
  return { kind: 'unknown', path: '/' }
}

export function pathForConsoleView(view: RoutableConsoleView): string {
  return PATH_BY_VIEW[view]
}

export function pathForNewTest(testType: 'content_intelligence' | 'ai_citations'): string {
  return testType === 'ai_citations' ? '/new/visibility' : '/new/content'
}

export function pathForResult(resultType: ConsoleResultType): string {
  return resultType === 'visibility' ? '/results/visibility' : '/results/content'
}

export function isPublicLoggedOutRoute(route: ParsedConsoleRoute): boolean {
  return route.kind === 'view' || route.kind === 'new'
}
