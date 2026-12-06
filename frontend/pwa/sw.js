/* Lead Orbit service worker (hand-written; built into dist/sw.js by the `pwa-service-worker` plugin in
 * vite.config.ts, which fills in the build version and the precache list). Registered in production builds only.
 *
 * - App shell: the entry scripts/styles, icons and the offline page are precached per build version; caches of
 *   older versions are deleted when a new worker activates.
 * - /assets/* (content-hashed, immutable): cache-first, kept across versions (so a tab still running the previous
 *   release can lazy-load its chunks), trimmed to the newest MAX_ASSETS entries.
 * - Page navigations: network-first; offline -> /offline.html. index.html itself is never cached, so a release is
 *   picked up at once.
 * - /api, /embed and /docs are never touched (no caching, no interception), nor are other origins.
 * - Web push: shows the alert and opens its link when clicked.
 */
const VERSION = '__BUILD_VERSION__'
const PRECACHE = __PRECACHE__
const SHELL_CACHE = `lo-shell-${VERSION}`
const ASSET_CACHE = 'lo-assets'
const STATIC_CACHE = 'lo-static'
const OFFLINE_URL = '/offline.html'
const MAX_ASSETS = 150

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll([OFFLINE_URL, ...PRECACHE]))
      .then(() => self.skipWaiting()),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys()
      await Promise.all(keys.filter((k) => k.startsWith('lo-shell-') && k !== SHELL_CACHE).map((k) => caches.delete(k)))
      await self.clients.claim()
    })(),
  )
})

function bypass(url) {
  return (
    url.origin !== self.location.origin ||
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/embed/') ||
    url.pathname === '/docs' ||
    url.pathname === '/sw.js'
  )
}

async function trim(cacheName, max) {
  const cache = await caches.open(cacheName)
  const keys = await cache.keys()
  for (let i = 0; i < keys.length - max; i++) await cache.delete(keys[i])
}

async function cacheFirst(request) {
  const cached = await caches.match(request)
  if (cached) return cached
  const response = await fetch(request)
  if (response.ok && response.type === 'basic') {
    const cache = await caches.open(ASSET_CACHE)
    await cache.put(request, response.clone())
    trim(ASSET_CACHE, MAX_ASSETS)
  }
  return response
}

async function staleWhileRevalidate(event) {
  const cache = await caches.open(STATIC_CACHE)
  const cached = await cache.match(event.request)
  const network = fetch(event.request)
    .then((response) => {
      if (response.ok && response.type === 'basic') cache.put(event.request, response.clone())
      return response
    })
    .catch(() => cached)
  if (cached) {
    event.waitUntil(network)
    return cached
  }
  return network
}

async function networkFirstNavigation(request) {
  try {
    return await fetch(request)
  } catch {
    const offline = await caches.match(OFFLINE_URL)
    return offline || new Response('You are offline.', { status: 503, headers: { 'Content-Type': 'text/plain' } })
  }
}

self.addEventListener('fetch', (event) => {
  const { request } = event
  if (request.method !== 'GET') return
  const url = new URL(request.url)
  if (bypass(url)) return
  if (request.mode === 'navigate') {
    event.respondWith(networkFirstNavigation(request))
    return
  }
  if (url.pathname.startsWith('/assets/')) {
    event.respondWith(cacheFirst(request))
    return
  }
  // Icons, fonts, the manifest and other files from public/: fast from cache, refreshed in the background.
  if (/\.(png|svg|ico|webp|jpg|jpeg|woff2?|webmanifest|json)$/.test(url.pathname)) {
    event.respondWith(staleWhileRevalidate(event))
  }
})

// ------------------------------------------------------------------ web push

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : '' }
  }
  const title = data.title || 'Lead Orbit'
  event.waitUntil(
    self.registration.showNotification(title, {
      body: data.body || '',
      icon: '/icons/icon-192.png',
      badge: '/icons/badge-96.png',
      tag: data.tag || undefined,
      renotify: !!data.tag,
      data: { url: data.url || '/' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const raw = (event.notification.data && event.notification.data.url) || '/'
  // Only ever open pages of this app.
  const target = new URL(raw, self.location.origin)
  const path = target.origin === self.location.origin ? target.pathname + target.search + target.hash : '/'
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const client = windows.find((c) => new URL(c.url).origin === self.location.origin)
      if (client) {
        // The open app navigates in place (client-side routing, no reload); see src/lib/pwa.ts.
        await client.focus()
        client.postMessage({ type: 'lo:navigate', url: path })
        return
      }
      await self.clients.openWindow(path)
    })(),
  )
})
