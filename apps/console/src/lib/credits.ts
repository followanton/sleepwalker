/**
 * Credits measure usage on a self-hosted instance. New accounts receive a
 * large grant (1,000,000 credits by default). A balance of 100,000 or more is
 * shown as "Unlimited", so the default grant keeps that label while it is used.
 */
export const UNLIMITED_CREDIT_BALANCE = 100_000

export function creditNumber(value?: string | number | null): number {
  if (value === null || value === undefined || value === '') return 0
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

/** Formats a credit amount with thousands separators and at most two decimals. */
export function formatCredits(value: number): string {
  if (!Number.isFinite(value) || Math.abs(value) < 0.005) return '0'
  const decimals = Number.isInteger(value) ? 0 : 2
  return value.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
}

export function isUnlimitedCreditBalance(value: number | null | undefined): boolean {
  return typeof value === 'number' && Number.isFinite(value) && value >= UNLIMITED_CREDIT_BALANCE
}

/** Formats an available balance: '--' while unknown, 'Unlimited' for very large grants. */
export function formatCreditBalance(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--'
  if (isUnlimitedCreditBalance(value)) return 'Unlimited'
  return formatCredits(value)
}
