/**
 * AC Export Module
 *
 * Transforms AI Citations Tracker test results into exportable formats:
 * - Plain text (for chat or email)
 * - Markdown (for LLMs like Claude)
 * - PDF (pdfmake: one-click download, functional layout)
 */

import { visibilityRateToBand } from './ciBands'
import { SLEEPWALKER_LOGO_SVG } from './brand'
import { markdownToPlainText, toParagraphs } from './aiMarkdown'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface ACPrompt {
  prompt: string
  platform: string
  mentioned: boolean
  mention_types: string[]
  response_text: string
  citations: string[]
}

export interface ACSectionSummary {
  // total_prompts is the SUCCESSFUL prompt count (denominator for mention_rate).
  // Errored prompts (provider 5xx, timeout) are excluded so platform reliability
  // doesn't depress the visibility metric. Mirror of backend `_build_summary`
  // and frontend `deriveAcRate` (App.vue).
  total_prompts: number
  mentioned_count: number
  mention_rate: number
  // Optional so older callers/snapshots without these fields still type-check.
  errored_count?: number
  attempted_count?: number
  brand_in_body_count: number
  brand_in_citations_count: number
  url_in_citations_count: number
  domain_in_citations_count: number
}

export interface ACCompetitor {
  name: string
  total_mentions: number
  in_body: number
  in_citations: number
}

export interface ACCitedDomain {
  domain: string
  count: number
}

export interface ACPlatformSection {
  key: string
  label: string
  summary: ACSectionSummary
  competitors: ACCompetitor[]
  cited_domains: ACCitedDomain[]
  prompts: ACPrompt[]
}

export interface ACTopSummary {
  summary: ACSectionSummary
  competitors: ACCompetitor[]
  cited_domains: ACCitedDomain[]
}

export interface ACExportData {
  header: {
    url: string
    brand: string
    mention_rate: number
    band: string
    analyzed_at: string
  }
  competitors_tracked: string[]
  top_summary: ACTopSummary
  sections: ACPlatformSection[]
}

export interface ACTestResult {
  url: string
  timestamp?: string
  ca_result?: {
    analysis_date?: string
    competitors?: string[]
    brand_name?: string
    url?: string
    domain?: string
    results?: Array<{
      prompt?: string
      platform?: string
      response_text?: string
      citations?: string[]
      mentioned?: boolean
      // Set by ac_query._error_prompt_result when an upstream call fails
      // (provider 5xx, timeout, missing API key, etc.). Used to exclude the
      // prompt from rate math: see `isErroredResult` below.
      error?: string | null
      body_mentions?: {
        brand_mentioned?: boolean
        url_mentioned?: boolean
        domain_mentioned?: boolean
      }
      citation_mentions?: {
        brand_mentioned?: boolean
        url_mentioned?: boolean
        domain_mentioned?: boolean
      }
      competitor_mentions?: {
        in_body?: string[]
        in_citations?: string[]
      }
    }>
    summary?: {
      mention_rate?: number
      total_prompts?: number
      mentioned_count?: number
      errored_count?: number
      attempted_count?: number
      brand_in_body_count?: number
      brand_in_citations_count?: number
      url_in_citations_count?: number
      domain_in_citations_count?: number
      competitors_tracked?: string[]
    }
  } | null
}

// Top-10 cap on cited-domains aggregate, matching dashboard behaviour.
const MAX_CITED_DOMAINS = 10

// ---------------------------------------------------------------------------
// Build Export Object
// ---------------------------------------------------------------------------

type RawACResult = NonNullable<NonNullable<ACTestResult['ca_result']>['results']>[number]

const PLATFORM_ORDER = ['perplexity', 'openai', 'grok', 'gemini']
const PLATFORM_LABELS: Record<string, string> = {
  perplexity: 'Perplexity',
  openai: 'ChatGPT',
  grok: 'Grok',
  gemini: 'Gemini',
  unknown: 'Unknown Provider',
}

function platformLabel(key: string): string {
  if (PLATFORM_LABELS[key]) return PLATFORM_LABELS[key]
  return key
    .split(/[_-]/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ') || 'Unknown Provider'
}

function orderedPlatformKeys(results: RawACResult[]): string[] {
  const firstSeen = new Map<string, number>()
  results.forEach((r, idx) => {
    const key = r.platform || 'unknown'
    if (!firstSeen.has(key)) firstSeen.set(key, idx)
  })

  return [...firstSeen.keys()].sort((a, b) => {
    const ai = PLATFORM_ORDER.indexOf(a)
    const bi = PLATFORM_ORDER.indexOf(b)
    if (ai !== -1 && bi !== -1) return ai - bi
    if (ai !== -1) return -1
    if (bi !== -1) return 1
    return (firstSeen.get(a) ?? 0) - (firstSeen.get(b) ?? 0)
  })
}

function plainText(value: unknown): string {
  if (value == null) return ''
  return typeof value === 'string' ? value : String(value)
}

function plainStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.map(plainText) : []
}

// pdfmake/fontkit's browser build can crash on emoji/surrogate pairs and some
// zero-width shaping characters (notably common in Grok/Gemini prose). Keep
// copy/markdown exports untouched, but make the PDF text layer fontkit-safe.
function safePdfText(value: unknown): string {
  return plainText(value)
    .replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, '')
    .replace(/[\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFE0E\uFE0F]/g, '')
    .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, '')
}

// Mirror of backend `_is_errored_result` (sleepwalker/ac_query.py) and
// `acIsErrored` (App.vue). Errored prompts must be excluded from the rate
// denominator so a transient platform 5xx doesn't fake a visibility drop.
function isErroredResult(r: RawACResult): boolean {
  if (!r) return false
  const err = typeof r.error === 'string' ? r.error.trim() : ''
  const text = r.response_text || ''
  return Boolean(err) || !text
}

function buildPrompt(r: RawACResult): ACPrompt {
  const body = r.body_mentions || {}
  const citation = r.citation_mentions || {}
  const mentionTypes: string[] = []
  if (body.brand_mentioned) mentionTypes.push('Brand in body')
  if (citation.brand_mentioned) mentionTypes.push('Brand in citations')
  if (body.url_mentioned) mentionTypes.push('URL in body')
  if (citation.url_mentioned) mentionTypes.push('URL in citations')
  if (body.domain_mentioned) mentionTypes.push('Domain in body')
  if (citation.domain_mentioned) mentionTypes.push('Domain in citations')

  return {
    prompt: plainText(r.prompt),
    platform: plainText(r.platform || 'unknown'),
    mentioned: r.mentioned === true || mentionTypes.length > 0,
    mention_types: mentionTypes,
    response_text: plainText(r.response_text),
    citations: plainStringArray(r.citations),
  }
}

function computeSectionSummary(results: RawACResult[]): ACSectionSummary {
  // Re-derive from raw results so exports stay correct even for runs persisted
  // before the backend "honest math" fix. Excludes errored prompts and uses
  // Math.ceil to match `deriveAcRate` (App.vue) and `_build_summary` (Python).
  const successful = results.filter((r) => !isErroredResult(r))
  const total = successful.length
  const erroredCount = results.length - total
  const mentioned = successful.filter((r) => r.mentioned).length
  return {
    total_prompts: total,
    mentioned_count: mentioned,
    mention_rate: total > 0 ? Math.ceil((mentioned / total) * 100) : 0,
    errored_count: erroredCount,
    attempted_count: results.length,
    brand_in_body_count: successful.filter((r) => r.body_mentions?.brand_mentioned).length,
    brand_in_citations_count: successful.filter((r) => r.citation_mentions?.brand_mentioned).length,
    url_in_citations_count: successful.filter((r) => r.citation_mentions?.url_mentioned).length,
    domain_in_citations_count: successful.filter((r) => r.citation_mentions?.domain_mentioned).length,
  }
}

function computeSectionCompetitors(
  results: RawACResult[],
  competitorsTracked: string[],
): ACCompetitor[] {
  if (competitorsTracked.length === 0) return []
  const stats: Record<string, ACCompetitor> = {}
  for (const comp of competitorsTracked) {
    stats[comp] = { name: comp, total_mentions: 0, in_body: 0, in_citations: 0 }
  }
  for (const r of results) {
    const cm = r.competitor_mentions || {}
    const inBody = cm.in_body || []
    const inCitations = cm.in_citations || []
    for (const comp of inBody) {
      if (stats[comp]) {
        stats[comp].in_body += 1
        stats[comp].total_mentions += 1
      }
    }
    for (const comp of inCitations) {
      if (stats[comp]) {
        stats[comp].in_citations += 1
        // Only increment total if not already counted from body (matches backend logic).
        if (!inBody.includes(comp)) stats[comp].total_mentions += 1
      }
    }
  }
  return Object.values(stats).sort((a, b) => b.total_mentions - a.total_mentions)
}

function computeSectionCitedDomains(results: RawACResult[]): ACCitedDomain[] {
  const counts: Record<string, number> = {}
  for (const r of results) {
    for (const url of r.citations || []) {
      try {
        const domain = new URL(url).hostname.replace(/^www\./, '')
        counts[domain] = (counts[domain] || 0) + 1
      } catch { /* skip invalid URLs */ }
    }
  }
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, MAX_CITED_DOMAINS)
    .map(([domain, count]) => ({ domain, count }))
}

function buildPlatformSection(
  key: ACPlatformSection['key'],
  label: string,
  results: RawACResult[],
  competitorsTracked: string[],
): ACPlatformSection {
  return {
    key,
    label,
    summary: computeSectionSummary(results),
    competitors: computeSectionCompetitors(results, competitorsTracked),
    cited_domains: computeSectionCitedDomains(results),
    prompts: results.map(buildPrompt),
  }
}

export function buildACExport(testResult: ACTestResult, brandName?: string): ACExportData | null {
  if (!testResult.ca_result?.summary) return null

  const { summary, results, analysis_date, competitors } = testResult.ca_result
  const allResults = results || []
  const competitorsTracked = plainStringArray(competitors || summary.competitors_tracked || [])

  const candidateSections: ACPlatformSection[] = orderedPlatformKeys(allResults).map((key) =>
    buildPlatformSection(
      key,
      platformLabel(key),
      allResults.filter((r) => (r.platform || 'unknown') === key),
      competitorsTracked,
    ),
  )
  const sections = candidateSections.filter((s) => s.summary.total_prompts > 0)

  const topSummary: ACTopSummary = {
    summary: computeSectionSummary(allResults),
    competitors: computeSectionCompetitors(allResults, competitorsTracked),
    cited_domains: computeSectionCitedDomains(allResults),
  }

  // Re-derive header rate from topSummary so exports of pre-fix runs still
  // show the corrected number. summary.mention_rate from the persisted JSON
  // may be stale (errored-included) for runs predating the backend fix.
  const mentionRate = topSummary.summary.mention_rate

  return {
    header: {
      url: testResult.url,
      brand: brandName || 'Unknown Brand',
      mention_rate: mentionRate,
      band: visibilityRateToBand(mentionRate) || 'Unknown',
      analyzed_at: analysis_date || testResult.timestamp || new Date().toISOString(),
    },
    competitors_tracked: competitorsTracked,
    top_summary: topSummary,
    sections,
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatDate(isoDate: string): string {
  try {
    return new Date(isoDate).toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  } catch {
    return isoDate
  }
}

// ---------------------------------------------------------------------------
// Plain text export (for chat or email)
// ---------------------------------------------------------------------------

function renderSummaryBlockPlainText(
  s: ACSectionSummary,
  competitors: ACCompetitor[],
  citedDomains: ACCitedDomain[],
  lines: string[],
): void {
  lines.push(`Summary`)
  lines.push(`${'─'.repeat(20)}`)
  const erroredSuffix = s.errored_count ? ` · ${s.errored_count} platform error(s) excluded` : ''
  lines.push(`Prompts: ${s.mentioned_count}/${s.total_prompts} mentioned (${s.mention_rate}%)${erroredSuffix}`)
  lines.push(`Brand in body: ${s.brand_in_body_count}`)
  lines.push(`Brand in citations: ${s.brand_in_citations_count}`)
  lines.push(`URL in citations: ${s.url_in_citations_count}`)
  lines.push(`Domain in citations: ${s.domain_in_citations_count}`)
  lines.push(``)

  if (competitors.length > 0) {
    lines.push(`Competitors`)
    lines.push(`${'─'.repeat(20)}`)
    competitors.forEach((c) => {
      lines.push(`- ${c.name}: total ${c.total_mentions} (body ${c.in_body}, citations ${c.in_citations})`)
    })
    lines.push(``)
  }

  if (citedDomains.length > 0) {
    lines.push(`Top 10 Cited Domains`)
    lines.push(`${'─'.repeat(20)}`)
    citedDomains.forEach((d) => {
      lines.push(`- ${d.domain} (${d.count})`)
    })
    lines.push(``)
  }
}

function renderSectionPlainText(section: ACPlatformSection, lines: string[]): void {
  lines.push(``)
  lines.push(`═══════════════════════════════════════════════`)
  lines.push(`PLATFORM: ${section.label.toUpperCase()}`)
  lines.push(`═══════════════════════════════════════════════`)
  lines.push(``)

  renderSummaryBlockPlainText(section.summary, section.competitors, section.cited_domains, lines)

  if (section.prompts.length > 0) {
    lines.push(`Prompts`)
    lines.push(`${'─'.repeat(20)}`)
    section.prompts.forEach((p, i) => {
      const status = p.mentioned ? '✓' : '✗'
      lines.push(`${i + 1}. [${status}] ${p.prompt}`)
      lines.push(`   Platform: ${p.platform}`)
      if (p.mention_types.length > 0) {
        lines.push(`   Mentions: ${p.mention_types.join(', ')}`)
      }
      if (p.response_text) {
        lines.push(``)
        lines.push(`   AI Response:`)
        const cleanText = p.response_text.replace(/<[^>]*>/g, '').trim()
        cleanText.split('\n').forEach((line) => {
          lines.push(`   ${line}`)
        })
      }
      if (p.citations.length > 0) {
        lines.push(``)
        lines.push(`   Citations:`)
        p.citations.forEach((c) => lines.push(`   - ${c}`))
      }
      lines.push(``)
    })
  }
}

export function generatePlainText(data: ACExportData): string {
  const lines: string[] = []

  lines.push(`SLEEPWALKER AI CITATIONS REPORT`)
  lines.push(`${'─'.repeat(45)}`)
  lines.push(``)
  lines.push(`URL: ${data.header.url}`)
  lines.push(`Brand: ${data.header.brand}`)
  lines.push(`Mention Rate: ${data.header.mention_rate}% (${data.header.band})`)
  lines.push(`Analyzed: ${formatDate(data.header.analyzed_at)}`)
  if (data.competitors_tracked.length > 0) {
    lines.push(`Competitors tracked: ${data.competitors_tracked.join(', ')}`)
  }
  lines.push(``)

  renderSummaryBlockPlainText(
    data.top_summary.summary,
    data.top_summary.competitors,
    data.top_summary.cited_domains,
    lines,
  )

  data.sections.forEach((section) => renderSectionPlainText(section, lines))

  return lines.join('\n')
}

export async function copyACReport(testResult: ACTestResult, brandName?: string): Promise<boolean> {
  const data = buildACExport(testResult, brandName)
  if (!data) return false

  const text = generatePlainText(data)
  await navigator.clipboard.writeText(text)
  return true
}

// ---------------------------------------------------------------------------
// Markdown Export (for LLMs like Claude)
// ---------------------------------------------------------------------------

function renderSummaryBlockMarkdown(
  s: ACSectionSummary,
  competitors: ACCompetitor[],
  citedDomains: ACCitedDomain[],
  lines: string[],
  headingLevel: number,
): void {
  const h = '#'.repeat(headingLevel)
  lines.push(`${h} Summary`)
  lines.push(``)
  lines.push(`| Metric | Count |`)
  lines.push(`|--------|-------|`)
  lines.push(`| Prompts Mentioned | ${s.mentioned_count}/${s.total_prompts} (${s.mention_rate}%) |`)
  if (s.errored_count) {
    lines.push(`| Platform errors excluded | ${s.errored_count} |`)
  }
  lines.push(`| Brand in body | ${s.brand_in_body_count} |`)
  lines.push(`| Brand in citations | ${s.brand_in_citations_count} |`)
  lines.push(`| URL in citations | ${s.url_in_citations_count} |`)
  lines.push(`| Domain in citations | ${s.domain_in_citations_count} |`)
  lines.push(``)

  if (competitors.length > 0) {
    lines.push(`${h} Competitors`)
    lines.push(``)
    lines.push(`| Competitor | Total | In body | In citations |`)
    lines.push(`|------------|-------|---------|--------------|`)
    competitors.forEach((c) => {
      lines.push(`| ${c.name} | ${c.total_mentions} | ${c.in_body} | ${c.in_citations} |`)
    })
    lines.push(``)
  }

  if (citedDomains.length > 0) {
    lines.push(`${h} Top 10 Cited Domains`)
    lines.push(``)
    citedDomains.forEach((d) => {
      lines.push(`- **${d.domain}** (${d.count})`)
    })
    lines.push(``)
  }
}

function renderSectionMarkdown(section: ACPlatformSection, lines: string[]): void {
  lines.push(``)
  lines.push(`---`)
  lines.push(``)
  lines.push(`## Platform: ${section.label}`)
  lines.push(``)

  renderSummaryBlockMarkdown(section.summary, section.competitors, section.cited_domains, lines, 3)

  if (section.prompts.length > 0) {
    lines.push(`### Prompts`)
    lines.push(``)
    section.prompts.forEach((p, i) => {
      const status = p.mentioned ? '✅' : '❌'
      lines.push(`#### ${i + 1}. ${status} ${p.prompt}`)
      lines.push(`- **Platform:** ${p.platform}`)
      if (p.mention_types.length > 0) {
        lines.push(`- **Mentions:** ${p.mention_types.join(', ')}`)
      }
      if (p.response_text) {
        lines.push(``)
        lines.push(`##### AI Response`)
        const cleanText = p.response_text.replace(/<[^>]*>/g, '').trim()
        lines.push(cleanText)
      }
      if (p.citations.length > 0) {
        lines.push(``)
        lines.push(`##### Citations`)
        p.citations.forEach((c) => lines.push(`- ${c}`))
      }
      lines.push(``)
    })
  }
}

export function generateMarkdown(data: ACExportData): string {
  const lines: string[] = []

  lines.push(`# Sleepwalker AI Citations Report`)
  lines.push(``)
  lines.push(`**URL:** ${data.header.url}`)
  lines.push(`**Brand:** ${data.header.brand}`)
  lines.push(`**Mention Rate:** ${data.header.mention_rate}% (${data.header.band})`)
  lines.push(`**Analyzed:** ${formatDate(data.header.analyzed_at)}`)
  if (data.competitors_tracked.length > 0) {
    lines.push(`**Competitors tracked:** ${data.competitors_tracked.join(', ')}`)
  }
  lines.push(``)

  renderSummaryBlockMarkdown(
    data.top_summary.summary,
    data.top_summary.competitors,
    data.top_summary.cited_domains,
    lines,
    2,
  )

  data.sections.forEach((section) => renderSectionMarkdown(section, lines))

  return lines.join('\n')
}

export async function copyACMarkdown(testResult: ACTestResult, brandName?: string): Promise<boolean> {
  const data = buildACExport(testResult, brandName)
  if (!data) return false

  const md = generateMarkdown(data)
  await navigator.clipboard.writeText(md)
  return true
}

// ---------------------------------------------------------------------------
// PDF Export (pdfmake)
// ---------------------------------------------------------------------------

type PdfMargin = [number, number, number, number]
type PdfBlock = Record<string, unknown>

const PDF_BORDER = '#e2e8f0'
const PDF_HEADER_FILL = '#f1f5f9'

function statsGrid(s: ACSectionSummary): PdfBlock {
  const cell = (label: string, value: string | number): PdfBlock => ({
    stack: [
      { text: String(value), fontSize: 16, bold: true, color: '#1e293b', alignment: 'center' },
      { text: label, fontSize: 8, color: '#64748b', alignment: 'center', margin: [0, 3, 0, 0] as PdfMargin },
    ],
    margin: [0, 4, 0, 4] as PdfMargin,
  })
  // Surface the errored-prompt exclusion in the Prompts label so PDF readers
  // can tell "real low rate" apart from "platform errors this run."
  const promptsLabel = s.errored_count
    ? `Prompts (${s.errored_count} excluded)`
    : 'Prompts'
  return {
    columns: [
      cell(promptsLabel, `${s.mentioned_count}/${s.total_prompts}`),
      cell('Mention Rate', `${s.mention_rate}%`),
      cell('Brand in body', s.brand_in_body_count),
      cell('Brand in citations', s.brand_in_citations_count),
      cell('URL in citations', s.url_in_citations_count),
      cell('Domain in citations', s.domain_in_citations_count),
    ],
    columnGap: 8,
    margin: [0, 0, 0, 12] as PdfMargin,
  }
}

function competitorsTable(competitors: ACCompetitor[]): PdfBlock | null {
  if (competitors.length === 0) return null
  const header = [
    { text: 'Competitor', style: 'tableHeader' },
    { text: 'Total', style: 'tableHeader', alignment: 'right' },
    { text: 'In body', style: 'tableHeader', alignment: 'right' },
    { text: 'In citations', style: 'tableHeader', alignment: 'right' },
  ]
  const rows = competitors.map((c) => [
    { text: safePdfText(c.name), style: 'tableCell' },
    { text: String(c.total_mentions), style: 'tableCell', alignment: 'right' },
    { text: String(c.in_body), style: 'tableCell', alignment: 'right' },
    { text: String(c.in_citations), style: 'tableCell', alignment: 'right' },
  ])
  return {
    table: {
      headerRows: 1,
      widths: ['*', 'auto', 'auto', 'auto'],
      body: [header, ...rows],
    },
    layout: {
      hLineWidth: () => 0.5,
      vLineWidth: () => 0,
      hLineColor: () => PDF_BORDER,
      fillColor: (rowIndex: number) => (rowIndex === 0 ? PDF_HEADER_FILL : null),
      paddingTop: () => 5,
      paddingBottom: () => 5,
    },
    margin: [0, 0, 0, 10] as PdfMargin,
  }
}

function citedDomainsTable(domains: ACCitedDomain[]): PdfBlock | null {
  if (domains.length === 0) return null
  const header = [
    { text: 'Domain', style: 'tableHeader' },
    { text: 'Citations', style: 'tableHeader', alignment: 'right' },
  ]
  const rows = domains.map((d) => [
    { text: safePdfText(d.domain), style: 'tableCell' },
    { text: String(d.count), style: 'tableCell', alignment: 'right' },
  ])
  return {
    table: { headerRows: 1, widths: ['*', 'auto'], body: [header, ...rows] },
    layout: {
      hLineWidth: () => 0.5,
      vLineWidth: () => 0,
      hLineColor: () => PDF_BORDER,
      fillColor: (rowIndex: number) => (rowIndex === 0 ? PDF_HEADER_FILL : null),
      paddingTop: () => 5,
      paddingBottom: () => 5,
    },
    margin: [0, 0, 0, 10] as PdfMargin,
  }
}

function summaryBlock(
  heading: string,
  s: ACSectionSummary,
  competitors: ACCompetitor[],
  citedDomains: ACCitedDomain[],
): PdfBlock[] {
  const out: PdfBlock[] = [
    { text: safePdfText(heading), style: 'sectionHeader' },
    statsGrid(s),
  ]
  const comp = competitorsTable(competitors)
  if (comp) {
    out.push({ text: 'Competitors', style: 'subSectionHeader' })
    out.push(comp)
  }
  const cited = citedDomainsTable(citedDomains)
  if (cited) {
    out.push({ text: 'Top 10 Cited Domains', style: 'subSectionHeader' })
    out.push(cited)
  }
  return out
}

function promptsBlock(prompts: ACPrompt[]): PdfBlock[] {
  if (prompts.length === 0) return []
  const out: PdfBlock[] = [{ text: 'Prompts', style: 'subSectionHeader' }]
  prompts.forEach((p, i) => {
    const status = p.mentioned ? 'MENTIONED' : 'NOT MENTIONED'
    const statusColor = p.mentioned ? '#166534' : '#991b1b'
    out.push({
      text: [
        { text: `${i + 1}. `, color: '#64748b' },
        { text: `[${status}] `, color: statusColor, bold: true, fontSize: 9 },
        { text: safePdfText(p.prompt), color: '#1e293b', bold: true },
      ],
      fontSize: 11,
      margin: [0, 12, 0, 6] as PdfMargin,
    })
    if (p.mention_types.length > 0) {
      out.push({
        text: safePdfText(`Mentions: ${p.mention_types.join(', ')}`),
        style: 'body',
        margin: [0, 0, 0, 4] as PdfMargin,
      })
    }
    if (p.response_text) {
      const flat = safePdfText(markdownToPlainText(p.response_text.replace(/<[^>]*>/g, '')))
      const paras = toParagraphs(flat)
      if (paras.length > 0) {
        out.push({ text: 'AI Response:', style: 'body', bold: true, margin: [0, 6, 0, 6] as PdfMargin })
        paras.forEach((para) => {
          out.push({ text: safePdfText(para), style: 'body', margin: [0, 0, 0, 6] as PdfMargin })
        })
      }
    }
    if (p.citations.length > 0) {
      out.push({ text: 'Citations:', style: 'body', bold: true, margin: [0, 6, 0, 4] as PdfMargin })
      out.push({ ul: p.citations.map(safePdfText), style: 'body' })
    }
  })
  return out
}


export async function downloadACPDF(testResult: ACTestResult, brandName?: string): Promise<boolean> {
  const data = buildACExport(testResult, brandName)
  if (!data) return false

  const pdfMakeModule: any = await import('pdfmake/build/pdfmake')
  const pdfFontsModule: any = await import('pdfmake/build/vfs_fonts')
  const pdfMake = pdfMakeModule.default || pdfMakeModule
  const pdfFonts = pdfFontsModule.default || pdfFontsModule
  if (pdfFonts.pdfMake?.vfs) pdfMake.vfs = pdfFonts.pdfMake.vfs
  else if (pdfFonts.vfs) pdfMake.vfs = pdfFonts.vfs

  const content: PdfBlock[] = [
    { svg: SLEEPWALKER_LOGO_SVG, width: 170, margin: [0, 0, 0, 16] as PdfMargin },
    { text: 'AI Citations Report', style: 'eyebrow' },
    { text: safePdfText(data.header.url), style: 'url' },
    { text: `${data.header.mention_rate}% Mention Rate (${data.header.band})`, style: 'band', margin: [0, 6, 0, 0] as PdfMargin },
    { text: safePdfText(`Brand: ${data.header.brand}`), style: 'meta' },
    { text: `Analyzed: ${formatDate(data.header.analyzed_at)}`, style: 'meta' },
    ...(data.competitors_tracked.length > 0
      ? [{ text: safePdfText(`Competitors tracked: ${data.competitors_tracked.join(', ')}`), style: 'meta' }]
      : []),
    { text: '', margin: [0, 12, 0, 0] as PdfMargin },
    ...summaryBlock(
      'Overall Summary',
      data.top_summary.summary,
      data.top_summary.competitors,
      data.top_summary.cited_domains,
    ),
  ]

  data.sections.forEach((section) => {
    content.push({
      text: safePdfText(`Platform: ${section.label}`),
      style: 'platformHeader',
      pageBreak: 'before',
    })
    summaryBlock('Summary', section.summary, section.competitors, section.cited_domains)
      .forEach((b) => content.push(b))
    promptsBlock(section.prompts).forEach((b) => content.push(b))
  })

  const docDefinition = {
    pageSize: 'A4' as const,
    pageMargins: [40, 50, 40, 50] as PdfMargin,
    content,
    styles: {
      eyebrow: { fontSize: 9, color: '#737373', bold: true, characterSpacing: 1, margin: [0, 0, 0, 6] as PdfMargin },
      url: { fontSize: 11, color: '#334155', margin: [0, 0, 0, 4] as PdfMargin },
      band: { fontSize: 14, bold: true, color: '#1e293b' },
      meta: { fontSize: 10, color: '#64748b', margin: [0, 3, 0, 0] as PdfMargin },
      sectionHeader: { fontSize: 13, bold: true, color: '#1e293b', margin: [0, 10, 0, 10] as PdfMargin },
      subSectionHeader: { fontSize: 11, bold: true, color: '#334155', margin: [0, 10, 0, 8] as PdfMargin },
      platformHeader: { fontSize: 15, bold: true, color: '#1e293b', margin: [0, 0, 0, 14] as PdfMargin },
      tableHeader: { fontSize: 9, bold: true, color: '#334155' },
      tableCell: { fontSize: 10, color: '#475569' },
      body: { fontSize: 10, color: '#475569', lineHeight: 1.35, margin: [0, 0, 0, 4] as PdfMargin },
    },
  }

  const filename = `sleepwalker-ac-report-${new Date().toISOString().slice(0, 10)}.pdf`
  pdfMake.createPdf(docDefinition as any).download(filename)
  return true
}
