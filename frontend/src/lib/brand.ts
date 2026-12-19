/**
 * White label (agencies): on an agency's own address (e.g. crm.agency.com) the app shows the agency's brand instead
 * of Lead Orbit. The brand comes from /api/v1/public/brand, which answers by host, and is loaded once before the app
 * renders so Lead Orbit never flashes on screen. On Lead Orbit's own hosts nothing is fetched.
 */
const APP_HOST = (import.meta.env.VITE_APP_HOST ?? '').trim().toLowerCase()
const SITE_HOST = APP_HOST.includes('.') ? APP_HOST.slice(APP_HOST.indexOf('.') + 1) : ''

export interface PublicBrand {
  white_label: true
  name: string
  logo_url: string | null
  logo_dark_url: string | null
  favicon_url: string | null
  primary_color: string
  support_email: string | null
  support_url: string | null
  sign_up: boolean
}

let current: PublicBrand | null = null

/** The agency's brand on its own address, or null (Lead Orbit). */
export const whiteLabel = (): PublicBrand | null => current

/** The product name to show people: the agency's on its address, else Lead Orbit. */
export const productName = () => current?.name ?? 'Lead Orbit'

function ours(host: string): boolean {
  const h = host.toLowerCase().split(':')[0]
  if (h === 'localhost' || h === '127.0.0.1' || h === '[::1]' || !h.includes('.')) return true
  if (!APP_HOST) return false // no split configured: ask (an unknown host may be an agency's)
  return h === APP_HOST || h === SITE_HOST || h === `www.${SITE_HOST}`
}

/** "#4f46e5" -> "243 75% 59%" (the format of the --primary CSS variable). */
function hexToHsl(hex: string): string | null {
  const m = /^#([0-9a-f]{6})$/i.exec(hex)
  if (!m) return null
  const n = parseInt(m[1], 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => v / 255)
  const max = Math.max(r, g, b), min = Math.min(r, g, b)
  const l = (max + min) / 2
  let h = 0, s = 0
  if (max !== min) {
    const d = max - min
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
    h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4
    h *= 60
  }
  return `${Math.round(h)} ${Math.round(s * 100)}% ${Math.round(l * 100)}%`
}

/** Dark text on light brand colours, white on dark ones. */
function foregroundFor(hex: string): string {
  const n = parseInt(hex.slice(1), 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255]
  return 0.299 * r + 0.587 * g + 0.114 * b > 165 ? '230 40% 10%' : '0 0% 100%'
}

function apply(b: PublicBrand) {
  document.title = b.name
  const root = document.documentElement
  const hsl = hexToHsl(b.primary_color)
  if (hsl) {
    root.style.setProperty('--primary', hsl)
    root.style.setProperty('--ring', hsl)
    root.style.setProperty('--primary-foreground', foregroundFor(b.primary_color))
  }
  for (const sel of ['meta[name="apple-mobile-web-app-title"]', 'meta[property="og:title"]', 'meta[property="og:site_name"]']) {
    document.querySelector(sel)?.setAttribute('content', b.name)
  }
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', b.primary_color)
  // Lead Orbit's icons and install manifest are replaced by the agency's favicon (or none).
  document.querySelectorAll('link[rel~="icon"], link[rel="apple-touch-icon"], link[rel="manifest"]').forEach((l) => l.remove())
  if (b.favicon_url) {
    const link = document.createElement('link')
    link.rel = 'icon'
    link.href = b.favicon_url
    document.head.appendChild(link)
  }
}

/** Load the brand for this host (at most 2.5 seconds; on failure the app shows Lead Orbit). */
export async function loadBrand(): Promise<void> {
  if (ours(window.location.host)) return
  const ctrl = new AbortController()
  const timer = window.setTimeout(() => ctrl.abort(), 2500)
  try {
    const r = await fetch('/api/v1/public/brand', { signal: ctrl.signal, credentials: 'omit' })
    if (!r.ok) return
    const b = (await r.json()) as PublicBrand | { white_label: false }
    if (b.white_label) {
      current = b
      apply(b)
    }
  } catch {
    // Network error or timeout: show the app as Lead Orbit rather than not at all.
  } finally {
    window.clearTimeout(timer)
  }
}
