/**
 * Highlight regression tests for renderAIMarkdown().
 *
 * The highlighter must visually agree with the backend's strict apex-only
 * citation classification (`_classify_citation_urls` in ac_query.py):
 *   - apex / www-apex citations get the full scheme + www prefix highlighted
 *   - subdomain citations get NO domain highlight (substring false positive
 *     was the bug fixed alongside these tests)
 *   - brand text matches case-insensitively at token boundaries
 *
 * Live-UI logic in App.vue::highlightMentions duplicates this same regex
 * construction; if you change one, change the other.
 */
import { describe, it, expect } from 'vitest'
import { renderAIMarkdown, sanitizeRenderedHtml } from './aiMarkdown'

const opts = {
  brandName: 'Acme Mobile',
  url: 'https://www.acmemobile.test/nl/',
  domain: 'acmemobile.test',
}

/** Extract every <mark>...</mark> payload, in document order. */
function marks(html: string): string[] {
  const re = /<mark[^>]*>([\s\S]*?)<\/mark>/g
  const out: string[] = []
  let m: RegExpExecArray | null
  while ((m = re.exec(html)) !== null) out.push(m[1])
  return out
}

describe('renderAIMarkdown: host-bounded URL/domain highlighting', () => {
  it('highlights full URL prefix when path matches saved URL', () => {
    const html = renderAIMarkdown('https://www.acmemobile.test/nl/help/how-to-use/', opts)
    expect(marks(html)).toContain('https://www.acmemobile.test/nl')
  })

  it('falls back to scheme+www+apex when path differs', () => {
    const html = renderAIMarkdown('https://www.acmemobile.test/blog/nl/example-post/', opts)
    // Domain pattern wins; full prefix is highlighted (not orphaned bare apex).
    expect(marks(html)).toContain('https://www.acmemobile.test')
  })

  it.each([
    'https://shop.acmemobile.test/nl/welcome/',
    'https://shop.acmemobile.test/en/registration/',
  ])('does not highlight the apex inside subdomain URL %s', url => {
    const html = renderAIMarkdown(url, opts)
    // Brand "Acme Mobile" (with space) is not a substring of the URL string
    // and the apex must not match inside `shop.acmemobile.test`.
    expect(marks(html)).toEqual([])
  })

  it('highlights bare apex in body prose (preceded by whitespace)', () => {
    const html = renderAIMarkdown('Visit acmemobile.test for details.', opts)
    expect(marks(html)).toContain('acmemobile.test')
  })

  it('does not highlight apex inside subdomain hostname in body prose', () => {
    const html = renderAIMarkdown('Try blog.acmemobile.test for promos.', opts)
    expect(marks(html)).toEqual([])
  })

  it('highlights the complete brand name in prose', () => {
    const html = renderAIMarkdown('The Acme Mobile app is great.', opts)
    expect(marks(html)).toContain('Acme Mobile')
  })

  it('does not highlight inside <a href="..."> attribute values', () => {
    // marked autolinks bare URLs into anchors; highlighter must skip tag
    // contents and only mark text-node content.
    const html = renderAIMarkdown('See https://www.acmemobile.test/nl/help/', opts)
    // The text node after the closing tag should still be marked, but the
    // href attribute itself must not contain a <mark> tag.
    expect(html).not.toMatch(/href="[^"]*<mark/i)
  })

  it('handles a bullet list of mixed citations correctly', () => {
    const md = [
      '- https://www.acmemobile.test/nl/help-support/',
      '- https://shop.acmemobile.test/nl/welcome/',
      '- https://shop.acmemobile.test/en/registration/',
    ].join('\n')
    const html = renderAIMarkdown(md, opts)
    const m = marks(html)
    // Exactly one apex highlight (from the first bullet); subdomains stay clean.
    const apexHits = m.filter((s) => s.includes('acmemobile.test'))
    expect(apexHits.length).toBe(1)
    expect(apexHits[0]).toBe('https://www.acmemobile.test/nl')
  })

  it('returns html unchanged when no brand/url/domain provided', () => {
    const html = renderAIMarkdown('Hello world', {})
    expect(html.trim()).toBe('<p>Hello world</p>')
    expect(marks(html)).toEqual([])
  })

  it('highlights brand text case-insensitively at token boundaries', () => {
    const html = renderAIMarkdown('Acme is visible, Acmeville is not, and ACME matches too.', {
      brandName: 'Acme',
    })
    expect(marks(html)).toEqual(['Acme', 'ACME'])
  })

  it('keeps URL/domain highlighting case-insensitive even when brand differs by case', () => {
    const html = renderAIMarkdown('Visit ACME.TEST for details.', {
      brandName: 'Acme',
      domain: 'acme.test',
    })
    expect(marks(html)).toEqual(['ACME.TEST'])
  })

  it('removes raw HTML execution vectors before rendering with v-html', () => {
    const html = renderAIMarkdown([
      '<script>alert("xss")</script>',
      '<img src=x onerror="alert(1)">',
      '<svg><script>alert(2)</script></svg>',
      '[click me](javascript:alert(3))',
    ].join('\n'), {})

    expect(html).not.toMatch(/<script/i)
    expect(html).not.toMatch(/<img/i)
    expect(html).not.toMatch(/<svg/i)
    expect(html).not.toMatch(/onerror/i)
    expect(html).not.toMatch(/javascript:/i)
  })

  it('keeps safe links and highlight marks after sanitization', () => {
    const html = renderAIMarkdown('[Acme Mobile](https://www.acmemobile.test/nl/)', opts)

    expect(html).toContain('<a href="https://www.acmemobile.test/nl/"')
    expect(html).toContain('target="_blank"')
    expect(html).toContain('rel="noopener noreferrer"')
    expect(html).toContain('<mark class="sw-print-highlight">Acme Mobile</mark>')
  })

  it('sanitizes direct rendered HTML snippets used by live response highlighting', () => {
    const html = sanitizeRenderedHtml('<p>ok</p><button onclick="alert(1)">bad</button><mark class="ac-highlight">hit</mark>')

    expect(html).toContain('<p>ok</p>')
    expect(html).not.toContain('<button')
    expect(html).not.toContain('onclick')
    expect(html).toContain('<mark class="ac-highlight">hit</mark>')
  })
})
