/**
 * Shared brand assets.
 *
 * Single source of truth for the Sleepwalker logo. The inlined SVG string
 * is consumed by the PDF exporters (ci-export.ts, ac-export.ts) via
 * pdfmake's `{ svg: ... }` node; the URL form is used by auth screens and
 * other HTML surfaces where `<img src="...">` is sufficient.
 */

import sleepwalkerLogoSvg from '@/assets/brand/sleepwalker_logo.svg?raw'

export const SLEEPWALKER_LOGO_SVG: string = sleepwalkerLogoSvg

export const SLEEPWALKER_LOGO_URL = '/brand/sw_new_full_black.svg'
