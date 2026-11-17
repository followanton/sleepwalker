/**
 * CI Export Module
 *
 * Transforms CI test results into exportable formats:
 * - Plain text (for chat or email)
 * - Markdown (for LLMs like Claude)
 * - PDF (pdfmake: one-click download, functional layout)
 */

import { scoreToBand } from './ciBands'
import { SLEEPWALKER_LOGO_SVG } from './brand'
import { markdownToPlainText, toParagraphs } from './aiMarkdown'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface CIExportSignal {
  name: string
  band: string
  explanation: string
}

export interface CIExportTrend {
  topic: string
  description: string
  gap: string
  action: string
}

export interface CIExportPromptSatisfaction {
  prompt: string
  match_reason: string
  gap: string
  action: string
}

export interface CIExportData {
  header: {
    url: string
    band: string
    analyzed_at: string
  }
  classification: {
    page_type: string
    industry: string
  }
  summary: string
  signals: CIExportSignal[]
  prompt_satisfaction: CIExportPromptSatisfaction[]
  trends: CIExportTrend[]
  recommendations: string[]
}

export interface TestResult {
  url: string
  timestamp?: string
  overall_score?: number | null
  overall_band?: string | null
  ca_result?: {
    scores?: {
      page_type?: string
      scope?: string
      sufficiency?: { score?: number; reasoning?: string }
      freshness?: { score?: number; reasoning?: string }
      trend_scores?: Array<{
        topic?: string
        gap?: string
        recommendation?: string
      }>
      top_recommendations?: string[]
      analysis_date?: string
    }
    trends?: {
      industry?: string
      trends?: Array<{ topic?: string; description?: string }>
      citations?: string[]
    }
    prompt_satisfaction?: Array<{
      prompt?: string
      match_reason?: string
      gap?: string
      action?: string
    }>
  } | null
}

// ---------------------------------------------------------------------------
// Build Export Object
// ---------------------------------------------------------------------------

export function buildCIExport(testResult: TestResult): CIExportData | null {
  if (!testResult.ca_result?.scores) return null

  const { scores, trends: trendsData, prompt_satisfaction } = testResult.ca_result
  const trendDescriptions = new Map<string, string>()

  // Build map of trend topic -> description
  trendsData?.trends?.forEach((t) => {
    if (t.topic) trendDescriptions.set(t.topic, t.description || '')
  })

  // Build signals from sufficiency + freshness
  const signals: CIExportSignal[] = []

  if (scores.sufficiency?.score != null) {
    signals.push({
      name: 'Content Depth',
      band: scoreToBand(scores.sufficiency.score) || 'Unknown',
      explanation: scores.sufficiency.reasoning || '',
    })
  }

  if (scores.freshness?.score != null) {
    signals.push({
      name: 'Content Freshness',
      band: scoreToBand(scores.freshness.score) || 'Unknown',
      explanation: scores.freshness.reasoning || '',
    })
  }

  // Build prompt satisfaction array
  const promptSatisfactionItems: CIExportPromptSatisfaction[] = (prompt_satisfaction || []).map((ps) => ({
    prompt: ps.prompt || '',
    match_reason: ps.match_reason || '',
    gap: ps.gap || '',
    action: ps.action || '',
  }))

  // Build trends with joined descriptions
  const trends: CIExportTrend[] = (scores.trend_scores || []).map((ts) => ({
    topic: ts.topic || '',
    description: trendDescriptions.get(ts.topic || '') || '',
    gap: ts.gap || '',
    action: ts.recommendation || '',
  }))

  return {
    header: {
      url: testResult.url,
      band: testResult.overall_band || scoreToBand(testResult.overall_score) || 'Unknown',
      analyzed_at: scores.analysis_date || testResult.timestamp || new Date().toISOString(),
    },
    classification: {
      page_type: scores.page_type?.replace(/_/g, ' ') || 'Unknown',
      industry: trendsData?.industry || 'Unknown',
    },
    summary: scores.scope || '',
    signals,
    prompt_satisfaction: promptSatisfactionItems,
    trends,
    recommendations: [...(scores.top_recommendations || [])],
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

export function generatePlainText(data: CIExportData): string {
  const lines: string[] = []

  lines.push(`SLEEPWALKER CONTENT INTELLIGENCE REPORT`)
  lines.push(`${'─'.repeat(45)}`)
  lines.push(``)
  lines.push(`URL: ${data.header.url}`)
  lines.push(`Result: ${data.header.band}`)
  lines.push(`Analyzed: ${formatDate(data.header.analyzed_at)}`)
  lines.push(`Page Type: ${data.classification.page_type} · Industry: ${data.classification.industry}`)
  lines.push(``)

  if (data.summary) {
    lines.push(`SUMMARY`)
    lines.push(`${'─'.repeat(20)}`)
    lines.push(data.summary)
    lines.push(``)
  }

  if (data.signals.length > 0) {
    lines.push(`SIGNALS`)
    lines.push(`${'─'.repeat(20)}`)
    data.signals.forEach((s) => {
      lines.push(`• ${s.name}: ${s.band}`)
      if (s.explanation) lines.push(`  ${s.explanation}`)
    })
    lines.push(``)
  }

  if (data.recommendations.length > 0) {
    lines.push(`RECOMMENDATIONS`)
    lines.push(`${'─'.repeat(20)}`)
    data.recommendations.forEach((r, i) => lines.push(`${i + 1}. ${r}`))
    lines.push(``)
  }

  if (data.prompt_satisfaction.length > 0) {
    lines.push(`MATCHING AI PROMPTS`)
    lines.push(`${'─'.repeat(20)}`)
    data.prompt_satisfaction.forEach((ps, i) => {
      if (i > 0) lines.push(``)
      lines.push(`• ${ps.prompt}`)
      if (ps.match_reason) lines.push(`  Why it matches: ${ps.match_reason}`)
      if (ps.gap) lines.push(`  Gap: ${ps.gap}`)
      if (ps.action) lines.push(`  Recommended Action: ${ps.action}`)
    })
    lines.push(``)
  }

  if (data.trends.length > 0) {
    lines.push(`TREND ALIGNMENT`)
    lines.push(`${'─'.repeat(20)}`)
    data.trends.forEach((t, i) => {
      if (i > 0) lines.push(``)
      lines.push(`• ${t.topic}`)
      if (t.gap) lines.push(`  Gap: ${t.gap}`)
      if (t.action) lines.push(`  Recommended Action: ${t.action}`)
    })
    lines.push(``)
  }

  return lines.join('\n')
}

export async function copyCIReport(testResult: TestResult): Promise<boolean> {
  const data = buildCIExport(testResult)
  if (!data) return false

  const text = generatePlainText(data)
  await navigator.clipboard.writeText(text)
  return true
}

// ---------------------------------------------------------------------------
// Markdown Export (for LLMs like Claude)
// ---------------------------------------------------------------------------

export function generateMarkdown(data: CIExportData): string {
  const lines: string[] = []

  lines.push(`# Sleepwalker Content Intelligence Report`)
  lines.push(``)
  lines.push(`**URL:** ${data.header.url}`)
  lines.push(`**Result:** ${data.header.band}`)
  lines.push(`**Analyzed:** ${formatDate(data.header.analyzed_at)}`)
  lines.push(`**Page Type:** ${data.classification.page_type} · **Industry:** ${data.classification.industry}`)
  lines.push(``)

  if (data.summary) {
    lines.push(`## Summary`)
    lines.push(``)
    lines.push(data.summary)
    lines.push(``)
  }

  if (data.signals.length > 0) {
    lines.push(`## Signals`)
    lines.push(``)
    data.signals.forEach((s) => {
      lines.push(`### ${s.name}: ${s.band}`)
      if (s.explanation) lines.push(`${s.explanation}`)
      lines.push(``)
    })
  }

  if (data.recommendations.length > 0) {
    lines.push(`## Recommendations`)
    lines.push(``)
    data.recommendations.forEach((r, i) => lines.push(`${i + 1}. ${r}`))
    lines.push(``)
  }

  if (data.prompt_satisfaction.length > 0) {
    lines.push(`## Matching AI Prompts`)
    lines.push(``)
    data.prompt_satisfaction.forEach((ps, i) => {
      if (i > 0) lines.push(`---`)
      lines.push(`### ${ps.prompt}`)
      if (ps.match_reason) lines.push(`**Why it matches:** ${ps.match_reason}`)
      if (ps.gap) lines.push(`**Gap:** ${ps.gap}`)
      if (ps.action) lines.push(`**Recommended Action:** ${ps.action}`)
      lines.push(``)
    })
  }

  if (data.trends.length > 0) {
    lines.push(`## Trend Alignment`)
    lines.push(``)
    data.trends.forEach((t, i) => {
      if (i > 0) lines.push(`---`)
      lines.push(`### ${t.topic}`)
      if (t.description) lines.push(`${t.description}`)
      if (t.gap) lines.push(`**Gap:** ${t.gap}`)
      if (t.action) lines.push(`**Recommended Action:** ${t.action}`)
      lines.push(``)
    })
  }

  return lines.join('\n')
}

export async function copyCIMarkdown(testResult: TestResult): Promise<boolean> {
  const data = buildCIExport(testResult)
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

function hrule(): PdfBlock {
  return {
    canvas: [{ type: 'line', x1: 0, y1: 0, x2: 515, y2: 0, lineWidth: 0.5, lineColor: '#e2e8f0' }],
    margin: [0, 10, 0, 10] as PdfMargin,
  }
}

/** Flatten markdown + split into paragraph blocks with consistent spacing. */
function paragraphBlocks(raw: string): PdfBlock[] {
  const flat = markdownToPlainText(raw)
  return toParagraphs(flat).map((para) => ({
    text: para,
    style: 'body',
    margin: [0, 0, 0, 6] as PdfMargin,
  }))
}

/** Labelled paragraph like "Gap: <text>" with leading margin for separation. */
function labelledParagraphs(label: string, raw: string): PdfBlock[] {
  const paras = toParagraphs(markdownToPlainText(raw))
  if (paras.length === 0) return []
  return paras.map((para, idx) => ({
    text:
      idx === 0
        ? [
            { text: `${label}: `, bold: true, color: '#334155' },
            { text: para },
          ]
        : para,
    style: 'body',
    margin: [0, idx === 0 ? 6 : 0, 0, idx === paras.length - 1 ? 6 : 4] as PdfMargin,
  }))
}

export async function downloadCIPDF(testResult: TestResult): Promise<boolean> {
  const data = buildCIExport(testResult)
  if (!data) return false

  const pdfMakeModule: any = await import('pdfmake/build/pdfmake')
  const pdfFontsModule: any = await import('pdfmake/build/vfs_fonts')
  const pdfMake = pdfMakeModule.default || pdfMakeModule
  const pdfFonts = pdfFontsModule.default || pdfFontsModule
  if (pdfFonts.pdfMake?.vfs) pdfMake.vfs = pdfFonts.pdfMake.vfs
  else if (pdfFonts.vfs) pdfMake.vfs = pdfFonts.vfs

  const docDefinition = {
    pageSize: 'A4' as const,
    pageMargins: [40, 50, 40, 50] as PdfMargin,
    content: [
      { svg: SLEEPWALKER_LOGO_SVG, width: 170, margin: [0, 0, 0, 16] as PdfMargin },
      { text: 'Content Intelligence Report', style: 'eyebrow' },
      { text: data.header.url, style: 'url' },
      { text: `Result: ${data.header.band}`, style: 'band', margin: [0, 6, 0, 0] as PdfMargin },
      { text: `Analyzed: ${formatDate(data.header.analyzed_at)}`, style: 'meta' },
      ...(data.classification.page_type || data.classification.industry
        ? [{
            text: [data.classification.page_type, data.classification.industry]
              .filter(Boolean).join(' · '),
            style: 'meta',
          }]
        : []),
      { text: '', margin: [0, 12, 0, 0] as PdfMargin },

      ...(data.summary
        ? [
            { text: 'Summary', style: 'sectionHeader' },
            ...paragraphBlocks(data.summary),
            { text: '', margin: [0, 6, 0, 0] as PdfMargin },
          ]
        : []),

      ...(data.signals.length > 0
        ? [
            { text: 'Signals', style: 'sectionHeader' },
            ...data.signals.flatMap((s, i) => [
              ...(i > 0 ? [hrule()] : []),
              { text: `${s.name}: ${s.band}`, style: 'signalTitle' },
              ...paragraphBlocks(s.explanation),
            ]),
            { text: '', margin: [0, 6, 0, 0] as PdfMargin },
          ]
        : []),

      ...(data.recommendations.length > 0
        ? [
            { text: 'Recommendations', style: 'sectionHeader' },
            { ol: data.recommendations, style: 'body' },
            { text: '', margin: [0, 6, 0, 0] as PdfMargin },
          ]
        : []),

      ...(data.prompt_satisfaction.length > 0
        ? [
            { text: 'Matching AI Prompts', style: 'sectionHeader' },
            ...data.prompt_satisfaction.flatMap((ps, i) => [
              ...(i > 0 ? [hrule()] : []),
              { text: ps.prompt, style: 'promptTitle' },
              ...labelledParagraphs('Why it matches', ps.match_reason),
              ...labelledParagraphs('Gap', ps.gap),
              ...labelledParagraphs('Recommended Action', ps.action),
            ]),
            { text: '', margin: [0, 6, 0, 0] as PdfMargin },
          ]
        : []),

      ...(data.trends.length > 0
        ? [
            { text: 'Recent Content Trends', style: 'sectionHeader' },
            ...data.trends.flatMap((t, i) => [
              ...(i > 0 ? [hrule()] : []),
              { text: t.topic, style: 'trendTitle' },
              ...paragraphBlocks(t.description),
              ...labelledParagraphs('Gap', t.gap),
              ...labelledParagraphs('Recommended Action', t.action),
            ]),
          ]
        : []),
    ],
    styles: {
      eyebrow: { fontSize: 9, color: '#737373', bold: true, characterSpacing: 1, margin: [0, 0, 0, 6] as PdfMargin },
      url: { fontSize: 11, color: '#334155', margin: [0, 0, 0, 4] as PdfMargin },
      band: { fontSize: 14, bold: true, color: '#1e293b' },
      meta: { fontSize: 10, color: '#64748b', margin: [0, 3, 0, 0] as PdfMargin },
      sectionHeader: { fontSize: 13, bold: true, color: '#1e293b', margin: [0, 10, 0, 8] as PdfMargin },
      signalTitle: { fontSize: 11, bold: true, color: '#334155', margin: [0, 6, 0, 6] as PdfMargin },
      promptTitle: { fontSize: 11, bold: true, color: '#334155', margin: [0, 6, 0, 6] as PdfMargin },
      trendTitle: { fontSize: 11, bold: true, color: '#334155', margin: [0, 6, 0, 6] as PdfMargin },
      body: { fontSize: 10, color: '#475569', lineHeight: 1.35, margin: [0, 0, 0, 4] as PdfMargin },
    },
  }

  const filename = `sleepwalker-ci-report-${new Date().toISOString().slice(0, 10)}.pdf`
  pdfMake.createPdf(docDefinition as any).download(filename)
  return true
}

