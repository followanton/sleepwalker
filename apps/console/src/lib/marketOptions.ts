export interface MarketOption {
  code: string
  name: string
}

export const LANGUAGE_OPTIONS: MarketOption[] = [
  // Western Europe
  { code: 'en', name: 'English' },
  { code: 'de', name: 'German' },
  { code: 'fr', name: 'French' },
  { code: 'es', name: 'Spanish' },
  { code: 'it', name: 'Italian' },
  { code: 'pt', name: 'Portuguese' },
  { code: 'nl', name: 'Dutch' },
  // Nordic
  { code: 'sv', name: 'Swedish' },
  { code: 'da', name: 'Danish' },
  { code: 'no', name: 'Norwegian' },
  { code: 'fi', name: 'Finnish' },
  // Central/Eastern Europe
  { code: 'et', name: 'Estonian' },
  { code: 'pl', name: 'Polish' },
  { code: 'cs', name: 'Czech' },
  { code: 'hu', name: 'Hungarian' },
  { code: 'ro', name: 'Romanian' },
  { code: 'uk', name: 'Ukrainian' },
  { code: 'ru', name: 'Russian' },
  { code: 'bg', name: 'Bulgarian' },
  { code: 'hr', name: 'Croatian' },
  // Mediterranean
  { code: 'el', name: 'Greek' },
  { code: 'tr', name: 'Turkish' },
  // Asia-Pacific
  { code: 'ja', name: 'Japanese' },
  { code: 'ko', name: 'Korean' },
  { code: 'zh', name: 'Chinese' },
  { code: 'th', name: 'Thai' },
  { code: 'vi', name: 'Vietnamese' },
  { code: 'id', name: 'Indonesian' },
  // Middle East
  { code: 'ar', name: 'Arabic' },
  { code: 'he', name: 'Hebrew' },
  // South Asia
  { code: 'hi', name: 'Hindi' },
]

export const COUNTRY_OPTIONS: MarketOption[] = [
  // North America
  { code: 'US', name: 'United States' },
  { code: 'CA', name: 'Canada' },
  // Western Europe
  { code: 'GB', name: 'United Kingdom' },
  { code: 'DE', name: 'Germany' },
  { code: 'FR', name: 'France' },
  { code: 'NL', name: 'Netherlands' },
  { code: 'BE', name: 'Belgium' },
  { code: 'AT', name: 'Austria' },
  { code: 'CH', name: 'Switzerland' },
  { code: 'IE', name: 'Ireland' },
  { code: 'LU', name: 'Luxembourg' },
  // Southern Europe
  { code: 'ES', name: 'Spain' },
  { code: 'PT', name: 'Portugal' },
  { code: 'IT', name: 'Italy' },
  { code: 'GR', name: 'Greece' },
  { code: 'CY', name: 'Cyprus' },
  // Nordic
  { code: 'SE', name: 'Sweden' },
  { code: 'DK', name: 'Denmark' },
  { code: 'NO', name: 'Norway' },
  { code: 'FI', name: 'Finland' },
  { code: 'IS', name: 'Iceland' },
  // Central/Eastern Europe
  { code: 'PL', name: 'Poland' },
  { code: 'CZ', name: 'Czechia' },
  { code: 'HU', name: 'Hungary' },
  { code: 'RO', name: 'Romania' },
  { code: 'BG', name: 'Bulgaria' },
  { code: 'HR', name: 'Croatia' },
  { code: 'SI', name: 'Slovenia' },
  { code: 'SK', name: 'Slovakia' },
  { code: 'EE', name: 'Estonia' },
  { code: 'LV', name: 'Latvia' },
  { code: 'LT', name: 'Lithuania' },
  { code: 'RS', name: 'Serbia' },
  { code: 'UA', name: 'Ukraine' },
  { code: 'RU', name: 'Russia' },
  // Turkey
  { code: 'TR', name: 'Turkey' },
  // Middle East
  { code: 'IL', name: 'Israel' },
  { code: 'AE', name: 'United Arab Emirates' },
  { code: 'SA', name: 'Saudi Arabia' },
  { code: 'QA', name: 'Qatar' },
  { code: 'KW', name: 'Kuwait' },
  { code: 'BH', name: 'Bahrain' },
  { code: 'JO', name: 'Jordan' },
  { code: 'EG', name: 'Egypt' },
  // Asia-Pacific
  { code: 'JP', name: 'Japan' },
  { code: 'KR', name: 'South Korea' },
  { code: 'CN', name: 'China' },
  { code: 'TW', name: 'Taiwan' },
  { code: 'HK', name: 'Hong Kong' },
  { code: 'SG', name: 'Singapore' },
  { code: 'MY', name: 'Malaysia' },
  { code: 'TH', name: 'Thailand' },
  { code: 'VN', name: 'Vietnam' },
  { code: 'ID', name: 'Indonesia' },
  { code: 'PH', name: 'Philippines' },
  { code: 'IN', name: 'India' },
  { code: 'AU', name: 'Australia' },
  { code: 'NZ', name: 'New Zealand' },
  // Latin America
  { code: 'MX', name: 'Mexico' },
  { code: 'BR', name: 'Brazil' },
  { code: 'AR', name: 'Argentina' },
  { code: 'CL', name: 'Chile' },
  { code: 'CO', name: 'Colombia' },
  // Africa
  { code: 'ZA', name: 'South Africa' },
  { code: 'NG', name: 'Nigeria' },
  { code: 'MA', name: 'Morocco' },
]

export const SUPPORTED_LANGUAGE_CODES = new Set(LANGUAGE_OPTIONS.map(option => option.code))
export const SUPPORTED_COUNTRY_CODES = new Set(COUNTRY_OPTIONS.map(option => option.code))

export const DEFAULT_COUNTRY_BY_LANGUAGE: Record<string, string> = {
  en: 'US', de: 'DE', fr: 'FR', es: 'ES', it: 'IT', pt: 'PT', nl: 'NL',
  sv: 'SE', da: 'DK', no: 'NO', fi: 'FI', et: 'EE', pl: 'PL', cs: 'CZ', hu: 'HU',
  ro: 'RO', uk: 'UA', ru: 'RU', bg: 'BG', hr: 'HR', el: 'GR', tr: 'TR',
  ja: 'JP', ko: 'KR', zh: 'CN', th: 'TH', vi: 'VN', id: 'ID',
  ar: 'SA', he: 'IL', hi: 'IN',
}

const LANGUAGE_NAMES = Object.fromEntries(LANGUAGE_OPTIONS.map(option => [option.code, option.name]))
const COUNTRY_NAMES = Object.fromEntries(COUNTRY_OPTIONS.map(option => [option.code, option.name]))

export function formatMarketContext(language?: string | null, country?: string | null): string {
  const languageCode = (language || 'en').toLowerCase()
  const countryCode = (country || 'US').toUpperCase()
  const languageName = LANGUAGE_NAMES[languageCode] || languageCode.toUpperCase()
  const countryName = COUNTRY_NAMES[countryCode] || countryCode
  return `${languageName} / ${countryName}`
}
