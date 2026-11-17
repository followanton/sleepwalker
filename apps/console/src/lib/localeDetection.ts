/**
 * URL Locale Detection Utility
 *
 * Detects language and country from URL patterns (in priority order):
 * 1. Subdomain: nl.example.com means Dutch, Netherlands
 * 2. Path with locale: /nl-nl/ means Dutch, Netherlands
 * 3. Path with language only: /nl/ means Dutch, Netherlands
 * 4. Country-code TLD: acme-outdoor.nl means Dutch, Netherlands
 * 5. Fallback: English, US
 */

import {
  DEFAULT_COUNTRY_BY_LANGUAGE,
  SUPPORTED_COUNTRY_CODES,
  SUPPORTED_LANGUAGE_CODES,
} from './marketOptions'

// Country-code TLDs mapped to language and country
const TLD_TO_LOCALE: Record<string, { language: string; country: string }> = {
  'nl': { language: 'nl', country: 'NL' },  // Netherlands
  'de': { language: 'de', country: 'DE' },  // Germany
  'fr': { language: 'fr', country: 'FR' },  // France
  'es': { language: 'es', country: 'ES' },  // Spain
  'it': { language: 'it', country: 'IT' },  // Italy
  'pt': { language: 'pt', country: 'PT' },  // Portugal
  'be': { language: 'nl', country: 'BE' },  // Belgium (default Dutch, could be French)
  'at': { language: 'de', country: 'AT' },  // Austria
  'ch': { language: 'de', country: 'CH' },  // Switzerland (default German)
  'se': { language: 'sv', country: 'SE' },  // Sweden
  'dk': { language: 'da', country: 'DK' },  // Denmark
  'no': { language: 'no', country: 'NO' },  // Norway
  'fi': { language: 'fi', country: 'FI' },  // Finland
  'ee': { language: 'et', country: 'EE' },  // Estonia
  'pl': { language: 'pl', country: 'PL' },  // Poland
  'cz': { language: 'cs', country: 'CZ' },  // Czech Republic
  'hu': { language: 'hu', country: 'HU' },  // Hungary
  'ro': { language: 'ro', country: 'RO' },  // Romania
  'gr': { language: 'el', country: 'GR' },  // Greece
  'tr': { language: 'tr', country: 'TR' },  // Turkey
  'ru': { language: 'ru', country: 'RU' },  // Russia
  'ua': { language: 'uk', country: 'UA' },  // Ukraine
  'jp': { language: 'ja', country: 'JP' },  // Japan
  'kr': { language: 'ko', country: 'KR' },  // South Korea
  'cn': { language: 'zh', country: 'CN' },  // China
  'tw': { language: 'zh', country: 'TW' },  // Taiwan
  'th': { language: 'th', country: 'TH' },  // Thailand
  'vn': { language: 'vi', country: 'VN' },  // Vietnam
  'id': { language: 'id', country: 'ID' },  // Indonesia
  'in': { language: 'hi', country: 'IN' },  // India
  'au': { language: 'en', country: 'AU' },  // Australia
  'nz': { language: 'en', country: 'NZ' },  // New Zealand
  'uk': { language: 'en', country: 'GB' },  // United Kingdom
  'ie': { language: 'en', country: 'IE' },  // Ireland
  'ca': { language: 'en', country: 'CA' },  // Canada
  'mx': { language: 'es', country: 'MX' },  // Mexico
  'br': { language: 'pt', country: 'BR' },  // Brazil
  'ar': { language: 'es', country: 'AR' },  // Argentina
  'cl': { language: 'es', country: 'CL' },  // Chile
  'co': { language: 'es', country: 'CO' },  // Colombia
  'za': { language: 'en', country: 'ZA' },  // South Africa
}

export interface LocaleResult {
  language: string
  country: string
  confidence: 'high' | 'medium' | 'low'
}

/**
 * Detect locale from URL
 *
 * Examples:
 * - nl.example.com: { language: 'nl', country: 'NL', confidence: 'high' }
 * - example.com/nl-nl/: { language: 'nl', country: 'NL', confidence: 'high' }
 * - example.com/nl-be/: { language: 'nl', country: 'BE', confidence: 'high' }
 * - example.com/nl/: { language: 'nl', country: 'NL', confidence: 'medium' }
 * - acme-outdoor.nl: { language: 'nl', country: 'NL', confidence: 'medium' }
 * - example.com: { language: 'en', country: 'US', confidence: 'low' }
 */
export function detectLocaleFromUrl(url: string): LocaleResult {
  const DEFAULT: LocaleResult = { language: 'en', country: 'US', confidence: 'low' }
  
  if (!url) return DEFAULT
  
  try {
    // Normalize URL
    let normalized = url.trim()
    if (!normalized.startsWith('http://') && !normalized.startsWith('https://')) {
      normalized = 'https://' + normalized
    }
    
    const parsed = new URL(normalized)
    const hostname = parsed.hostname.toLowerCase()
    const pathname = parsed.pathname.toLowerCase()
    
    // 1. Check subdomain: nl.example.com
    const subdomainMatch = hostname.match(/^([a-z]{2})\./)
    if (subdomainMatch?.[1]) {
      const lang = subdomainMatch[1]
      if (SUPPORTED_LANGUAGE_CODES.has(lang)) {
        const country = DEFAULT_COUNTRY_BY_LANGUAGE[lang] ?? 'US'
        return { language: lang, country, confidence: 'high' }
      }
    }

    // 2. Check path for locale pattern: /nl-nl/, /en-us/, /nl-be/
    const pathLocaleMatch = pathname.match(/^\/([a-z]{2})-([a-z]{2})(?:\/|$)/)
    if (pathLocaleMatch?.[1] && pathLocaleMatch[2]) {
      const lang = pathLocaleMatch[1]
      const country = pathLocaleMatch[2].toUpperCase()
      if (SUPPORTED_LANGUAGE_CODES.has(lang) && SUPPORTED_COUNTRY_CODES.has(country)) {
        return { language: lang, country, confidence: 'high' }
      }
    }

    // 3. Check path for language-only pattern: /nl/, /de/, /fr/
    const pathLangMatch = pathname.match(/^\/([a-z]{2})(?:\/|$)/)
    if (pathLangMatch?.[1]) {
      const lang = pathLangMatch[1]
      if (SUPPORTED_LANGUAGE_CODES.has(lang)) {
        const country = DEFAULT_COUNTRY_BY_LANGUAGE[lang] ?? 'US'
        return { language: lang, country, confidence: 'medium' }
      }
    }

    // 4. Check TLD for country-code domains: .nl, .de, .fr, etc.
    const tldMatch = hostname.match(/\.([a-z]{2})$/)
    if (tldMatch?.[1]) {
      const tld = tldMatch[1]
      const locale = TLD_TO_LOCALE[tld]
      if (locale) {
        return { language: locale.language, country: locale.country, confidence: 'medium' }
      }
    }

    // 5. Fallback to default
    return DEFAULT
    
  } catch {
    return DEFAULT
  }
}
