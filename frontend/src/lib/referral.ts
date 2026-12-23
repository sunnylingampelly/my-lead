/** A referral code from a `?ref=` link, kept in this browser for 30 days and sent when the person creates their first
 * organization (that also covers Google sign-up, which leaves the app and comes back). The latest link wins. */
const KEY = 'lo_ref'
const DAYS = 30

interface Saved {
  code: string
  at: number
}

function read(): Saved | null {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Saved | null
    if (!v || typeof v.code !== 'string' || Date.now() - v.at > DAYS * 86_400_000) return null
    return v
  } catch {
    return null
  }
}

export const referral = {
  /** On app start: remember ?ref=CODE (replacing an earlier one). */
  capture: () => {
    try {
      const code = new URLSearchParams(window.location.search).get('ref')?.replace(/[^a-z0-9]/gi, '').toUpperCase()
      if (code && code.length >= 4 && code.length <= 16) localStorage.setItem(KEY, JSON.stringify({ code, at: Date.now() }))
    } catch {
      /* storage off: no referral */
    }
  },
  get: (): string | null => read()?.code ?? null,
  clear: () => {
    try {
      localStorage.removeItem(KEY)
    } catch {
      /* nothing to clear */
    }
  },
}
