/**
 * Cookie consent for the marketing site. Strictly necessary storage (sign-in, theme, this choice) is always on;
 * anything optional (analytics, marketing) may only load when `hasConsent()` says so. Today the site loads no
 * analytics or marketing tools, so the choice is recorded for when one is added. A choice lasts 12 months, then the
 * banner asks again.
 */
export type ConsentCategory = 'analytics' | 'marketing'

export interface Consent {
  v: 1
  analytics: boolean
  marketing: boolean
  at: string // when the visitor chose (ISO)
}

const KEY = 'lo-cookie-consent'
const MAX_AGE_MS = 365 * 24 * 60 * 60 * 1000
export const OPEN_EVENT = 'lo:cookie-settings'
export const CHANGE_EVENT = 'lo:cookie-consent'

export function getConsent(): Consent | null {
  try {
    const c = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Consent | null
    if (!c || c.v !== 1 || Date.now() - Date.parse(c.at) > MAX_AGE_MS) return null
    return c
  } catch {
    return null
  }
}

export function saveConsent(choice: Pick<Consent, ConsentCategory>) {
  const c: Consent = { v: 1, analytics: choice.analytics, marketing: choice.marketing, at: new Date().toISOString() }
  try {
    localStorage.setItem(KEY, JSON.stringify(c))
  } catch {
    // Private mode or storage full: the choice holds for this page view only.
  }
  window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: c }))
}

/** Whether optional tools of this kind may load. */
export function hasConsent(category: ConsentCategory): boolean {
  return getConsent()?.[category] === true
}

/** Opens the cookie settings (the footer's "Cookie settings" link). */
export function openCookieSettings() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}
