/**
 * AI response markdown helpers, used by export-scoped Printable components.
 *
 * Duplicates logic from App.vue (stripCitations / fixMalformedLinkText /
 * highlightMentions) intentionally so that export code stays isolated from
 * live result rendering. If the live-UI renderer evolves, reconcile here.
 */

import DOMPurify, { type Config } from 'dompurify'
import { marked } from 'marked'

const AI_HTML_SANITIZE_CONFIG: Config = {
  USE_PROFILES: { html: true },
  ADD_TAGS: ['mark'],
  ADD_ATTR: ['target', 'rel', 'class'],
  FORBID_TAGS: ['style', 'script', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'textarea', 'select', 'img', 'svg', 'math'],
  FORBID_ATTR: ['style'],
}

export function sanitizeRenderedHtml(html: string): string {
  if (!html) return ''
  return DOMPurify.sanitize(html, AI_HTML_SANITIZE_CONFIG)
}

/** Remove citation markers like [1], [2][3]; collapse spaces. */
export function stripCitations(text: string): string {
  let cleaned = text.replace(/\[\d+\]/g, '')
  cleaned = cleaned.replace(/ {2,}/g, ' ')
  cleaned = cleaned.replace(/\s+([.,;:!?])/g, '$1')
  return cleaned.trim()
}

/** Mark every <a> as opening in a new tab + safe rel attrs. Idempotent. */
export function openLinksInNewTab(html: string): string {
  if (!html) return html
  return html.replace(/<a\b([^>]*?)>/gi, (match, attrs) =>
    /\btarget\s*=/.test(attrs)
      ? match
      : `<a${attrs} target="_blank" rel="noopener noreferrer">`
  )
}

/** Fix malformed link text like 'example.com">https://...' → 'https://...'. */
export function fixMalformedLinkText(text: string): string {
  let t = text
  t = t.replace(/\[([^\]]+)\]\(\s*(?:javascript|data|vbscript):[^)]*\)/gi, '$1')
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}">/gi, '')
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}&quot;&gt;/gi, '')
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}"&gt;/gi, '')
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}&quot;>/gi, '')
  return t
}

/** Flatten inline markdown markers (bold, italic, inline code, links, images). */
function flattenInline(text: string): string {
  let t = text
  t = t.replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
  t = t.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1 ($2)')
  t = t.replace(/`([^`]+)`/g, '$1')
  t = t.replace(/(\*\*|__)(.+?)\1/g, '$2')
  t = t.replace(/(?<!\w)([*_])(.+?)\1(?!\w)/g, '$2')
  return t.replace(/\s+/g, ' ').trim()
}

/**
 * Flatten Markdown to plain readable prose for pdfmake, using marked's block
 * lexer so every block-level element (heading, paragraph, list, table,
 * blockquote, code) becomes one discrete chunk separated by exactly one blank
 * line. This matches the way the live UI paginates content and guarantees
 * uniform paragraph spacing in the exported PDF.
 */
export function markdownToPlainText(md: string): string {
  if (!md) return ''
  const cleaned = stripCitations(fixMalformedLinkText(md))

  // marked.lexer returns top-level block tokens in source order.
  let tokens: any[]
  try {
    tokens = marked.lexer(cleaned) as any[]
  } catch {
    return cleaned.trim()
  }

  const blocks: string[] = []

  const renderTokens = (nested: any[] | undefined): string => {
    if (!nested) return ''
    return nested.map((t) => (t.type === 'text' ? t.text : t.raw || '')).join('')
  }

  for (const tok of tokens) {
    switch (tok.type) {
      case 'heading':
      case 'paragraph':
        blocks.push(flattenInline(tok.text ?? renderTokens(tok.tokens)))
        break
      case 'list': {
        const items = (tok.items || []).map(
          (it: any) => `• ${flattenInline(it.text ?? renderTokens(it.tokens))}`,
        )
        if (items.length > 0) blocks.push(items.join('\n'))
        break
      }
      case 'table': {
        const header = (tok.header || []).map((c: any) => flattenInline(c.text ?? '')).join(' · ')
        const rows = (tok.rows || []).map((row: any) =>
          row.map((c: any) => flattenInline(c.text ?? '')).join(' · '),
        )
        const all = [header, ...rows].filter((r) => r.length > 0)
        if (all.length > 0) blocks.push(all.join('\n'))
        break
      }
      case 'blockquote':
        blocks.push(flattenInline(tok.text ?? renderTokens(tok.tokens)))
        break
      case 'code':
        if (tok.text) blocks.push(tok.text.trim())
        break
      case 'hr':
      case 'space':
        break
      default:
        if (typeof tok.text === 'string' && tok.text.trim()) {
          blocks.push(flattenInline(tok.text))
        }
    }
  }

  return blocks
    .map((b) => b.trim())
    .filter((b) => b.length > 0)
    .join('\n\n')
}

/**
 * Split prose into paragraphs suitable for rendering as separate pdfmake
 * blocks (so paragraph breaks get real vertical space instead of the single
 * blank-line gap pdfmake gives to `\n\n` inside one text node). Any single
 * `\n` inside a paragraph is kept as a soft line break.
 */
export function toParagraphs(text: string): string[] {
  if (!text) return []
  return text
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter((p) => p.length > 0)
}

export interface HighlightOptions {
  brandName?: string
  url?: string
  domain?: string
}

/**
 * Render markdown to HTML and optionally highlight brand / URL / domain
 * mentions with <mark class="ac-highlight">. Escaping mirrors the live UI:
 * only text nodes get rewritten, never HTML attributes.
 */
export function renderAIMarkdown(text: string, opts: HighlightOptions = {}): string {
  if (!text) return ''
  const cleaned = stripCitations(fixMalformedLinkText(text))
  const html = sanitizeRenderedHtml(openLinksInNewTab(marked.parse(cleaned, { async: false }) as string))

  const { brandName = '', url = '', domain = '' } = opts
  if (!brandName && !url && !domain) return html

  const escapeRegex = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const toHtmlEntities = (s: string) => {
    if (typeof document === 'undefined') return s
    const div = document.createElement('div')
    div.textContent = s
    return div.innerHTML
  }

  // Host-boundary assertions keep the apex from matching inside a longer
  // hostname (e.g. `acmemobile.test` should not light up inside
  // `shop.acmemobile.test`). Mirrors the backend's apex-only citation
  // classification. Brand matching is case-insensitive but token-boundary-aware,
  // so "ACME" matches tracked "Acme" without matching "acme" inside
  // "Acmeville".
  const HOST_LB = '(?<![a-z0-9.-])'
  const HOST_LA = '(?![a-z0-9.-])'
  const urlBareApex = url.replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/\/$/, '')
  const urlBare = escapeRegex(toHtmlEntities(urlBareApex))
  const urlPattern = urlBare ? `${HOST_LB}(?:https?:\\/\\/)?(?:www\\.)?${urlBare}${HOST_LA}` : ''
  const domainBare = escapeRegex(toHtmlEntities(domain))
  const domainPattern = domainBare ? `${HOST_LB}(?:https?:\\/\\/)?(?:www\\.)?${domainBare}${HOST_LA}` : ''

  const brandEntity = toHtmlEntities(brandName)
  const buildTokenBrandPattern = (s: string) => {
    const tokens = s.toLowerCase().match(/[a-z0-9]+/g) || []
    if (!tokens.length) return ''
    return `(?<![A-Za-z0-9])${tokens.map(escapeRegex).join('[^A-Za-z0-9]+')}(?![A-Za-z0-9])`
  }
  const brandPattern = buildTokenBrandPattern(brandEntity)
  const patterns = [
    brandPattern,
    urlPattern,
    domainPattern,
  ]
    .filter((p) => p.length > 0)
    .sort((a, b) => b.length - a.length)

  if (!patterns.length) return html

  const regex = new RegExp(`(${patterns.join('|')})`, 'gi')
  return sanitizeRenderedHtml(html
    .split(/(<[^>]*>)/)
    .map((part) =>
      part.startsWith('<')
        ? part
        : part.replace(regex, (match) => {
          // URL/domain and brand matches are case-insensitive. Brand/name
          // matches still require complete tokens via brandPattern.
          return `<mark class="sw-print-highlight">${match}</mark>`
        }),
    )
    .join(''))
}
