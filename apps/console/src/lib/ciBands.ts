export const CI_BANDS = [
  { label: 'Strong', lowerBound: 85, letter: 'S', rank: 4 },
  { label: 'Good', lowerBound: 70, letter: 'G', rank: 3 },
  { label: 'Average', lowerBound: 55, letter: 'A', rank: 2 },
  { label: 'Weak', lowerBound: 40, letter: 'W', rank: 1 },
  { label: 'Critical', lowerBound: 0, letter: 'C', rank: 0 },
] as const

export const AC_VISIBILITY_BANDS = [
  { label: 'Strong', lowerBound: 75, letter: 'S', rank: 4 },
  { label: 'Good', lowerBound: 50, letter: 'G', rank: 3 },
  { label: 'Average', lowerBound: 25, letter: 'A', rank: 2 },
  { label: 'Weak', lowerBound: 10, letter: 'W', rank: 1 },
  { label: 'Critical', lowerBound: 0, letter: 'C', rank: 0 },
] as const

export const CI_ALERT_BANDS = CI_BANDS.filter((band) => band.label !== 'Critical')

export type CIBandLabel = (typeof CI_BANDS)[number]['label']

const BAND_MAP = new Map(CI_BANDS.map((band) => [band.label.toLowerCase(), band]))

export function normalizeBand(value: string | null | undefined): CIBandLabel | null {
  if (!value) return null
  return BAND_MAP.get(value.trim().toLowerCase())?.label ?? null
}

export function scoreToBand(score: number | null | undefined): CIBandLabel | null {
  if (score == null) return null
  return CI_BANDS.find((band) => score >= band.lowerBound)?.label ?? 'Critical'
}

export function visibilityRateToBand(rate: number | null | undefined): CIBandLabel | null {
  if (rate == null) return null
  return AC_VISIBILITY_BANDS.find((band) => rate >= band.lowerBound)?.label ?? 'Critical'
}

export function bandClass(value: string | null | undefined): string {
  const band = normalizeBand(value)
  return band ? `band-${band.toLowerCase()}` : 'band-unknown'
}

export function bandLetter(value: string | null | undefined): string {
  const band = normalizeBand(value)
  return band ? BAND_MAP.get(band.toLowerCase())?.letter ?? '•' : '•'
}

export function bandRank(value: string | null | undefined): number | null {
  const band = normalizeBand(value)
  return band ? BAND_MAP.get(band.toLowerCase())?.rank ?? null : null
}

export function canonicalAlertThreshold(threshold: number | null | undefined): number | null {
  if (threshold == null) return null
  const weakestAlertBand = CI_ALERT_BANDS[CI_ALERT_BANDS.length - 1]
  return CI_ALERT_BANDS.find((band) => threshold >= band.lowerBound)?.lowerBound ?? weakestAlertBand!.lowerBound
}

export function alertThresholdToBand(threshold: number | null | undefined): CIBandLabel | null {
  const canonicalThreshold = canonicalAlertThreshold(threshold)
  return canonicalThreshold == null ? null : scoreToBand(canonicalThreshold)
}

export function statusDisplayLabel(status: string | null | undefined): string {
  if (!status) return 'Unknown'
  if (status === 'site_error') return 'Site Error'
  if (status === 'denied') return 'Denied'
  return normalizeBand(status) ?? `${status.charAt(0).toUpperCase()}${status.slice(1)}`
}
