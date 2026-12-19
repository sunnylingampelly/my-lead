/**
 * The website and the app on separate hosts, like brevo.com and app.brevo.com: leadorbit.si is the marketing
 * site (even when signed in) and app.leadorbit.si is the workspace.
 *
 * VITE_APP_HOST (build time) names the app host, e.g. "app.leadorbit.si". The site host is that minus its
 * first label ("leadorbit.si", and "www.leadorbit.si" too). Unset, or opened on any other host (localhost,
 * an old domain), there is no split and every page is served where it is opened, as before.
 *
 * Sign-in is shared through a cookie on the parent domain (COOKIE_DOMAIN on the backend).
 */

const APP_HOST = (import.meta.env.VITE_APP_HOST ?? '').trim().toLowerCase()
const SITE_HOST = APP_HOST.includes('.') ? APP_HOST.slice(APP_HOST.indexOf('.') + 1) : ''

function current(): string {
  return window.location.host.toLowerCase()
}

export function onApp(): boolean {
  return !!APP_HOST && current() === APP_HOST
}

export function onSite(): boolean {
  const h = current()
  return !!SITE_HOST && (h === SITE_HOST || h === `www.${SITE_HOST}`)
}

/** True when this page is on one of the two split hosts. */
export function split(): boolean {
  return onApp() || onSite()
}

export function appUrl(path: string): string {
  return `${window.location.protocol}//${APP_HOST}${path}`
}

export function siteUrl(path: string): string {
  return `${window.location.protocol}//${SITE_HOST}${path}`
}

/** A link into the workspace: a full app-host address from the website, a plain path everywhere else. */
export function appHref(path: string): string {
  return onSite() ? appUrl(path) : path
}

/** A link to the website: a full site address from the app host, a plain path everywhere else. */
export function siteHref(path: string): string {
  return onApp() ? siteUrl(path) : path
}

const MARKETING = ['/welcome', '/pricing', '/agencies', '/contact', '/terms', '/refund-policy', '/privacy-policy']
const MARKETING_PREFIX = ['/blog', '/products/']
// Pages served on both hosts: links in emails and pages shared with contacts (meetings, unsubscribe, privacy
// requests, client reports) and local developer tools.
const SHARED_PREFIX = ['/m/', '/r/', '/unsubscribe', '/privacy/', '/verify-sender', '/dev/']

export type RouteKind = 'marketing' | 'shared' | 'app'

export function routeKind(pathname: string): RouteKind {
  const p = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  if (p === '/' || MARKETING.includes(p) || MARKETING_PREFIX.some((m) => p === m || p.startsWith(m.endsWith('/') ? m : `${m}/`)))
    return 'marketing'
  if (SHARED_PREFIX.some((s) => p === s.replace(/\/$/, '') || p.startsWith(s))) return 'shared'
  return 'app'
}

/**
 * Where this path belongs when it is opened on the wrong host: the full address on the other host, or null
 * to stay. "/" on the app host stays (the workspace home); everything else marketing goes to the website.
 */
export function wrongHost(pathname: string, search: string, hash: string): string | null {
  const kind = routeKind(pathname)
  if (kind === 'shared') return null
  if (onSite() && kind === 'app') return appUrl(pathname + search + hash)
  if (onApp() && kind === 'marketing' && pathname !== '/') return siteUrl(pathname + search + hash)
  return null
}
