/** Installable app (PWA) and web push on this device.
 *
 * - The service worker (pwa/sw.js, built to /sw.js) is registered in production builds only.
 * - Chrome/Edge/Android offer installation through `beforeinstallprompt`; we keep the event and show an
 *   "Install app" item in the profile menu instead of the browser's own banner. iPhone/iPad have no such event:
 *   people add the app from Safari's Share menu (we show how).
 * - Push: subscribe this browser with the platform's VAPID public key and send the subscription to the backend.
 */
import { useSyncExternalStore } from 'react'
import { userApi } from '@/api/services'

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

let deferredPrompt: BeforeInstallPromptEvent | null = null
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

export function isStandalone(): boolean {
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  )
}

export function isIos(): boolean {
  const ua = navigator.userAgent
  // iPadOS reports itself as a Mac; a touch screen gives it away.
  return /iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)
}

/** Call once at start-up. `navigate` opens a notification's link inside the running app (no reload). */
export function initPwa(navigate: (url: string) => void): void {
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault()
    deferredPrompt = e as BeforeInstallPromptEvent
    emit()
  })
  window.addEventListener('appinstalled', () => {
    deferredPrompt = null
    emit()
  })
  if (!import.meta.env.PROD || !('serviceWorker' in navigator)) return
  navigator.serviceWorker.addEventListener('message', (e: MessageEvent) => {
    const msg = e.data as { type?: string; url?: unknown } | null
    if (msg?.type === 'lo:navigate' && typeof msg.url === 'string' && msg.url.startsWith('/') && !msg.url.startsWith('//')) {
      navigate(msg.url)
    }
  })
  const register = () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {
      /* no offline support or push on this device; the app works as before */
    })
  }
  if (document.readyState === 'complete') register()
  else window.addEventListener('load', register, { once: true })
}

function subscribeInstall(cb: () => void) {
  listeners.add(cb)
  return () => {
    listeners.delete(cb)
  }
}

/** What the profile menu can offer: a real install prompt, or (iPhone/iPad Safari) the Add to Home Screen hint. */
export function useInstallApp() {
  const prompt = useSyncExternalStore(subscribeInstall, () => deferredPrompt)
  const installed = isStandalone()
  return {
    canPrompt: !!prompt && !installed,
    showIosHint: !prompt && !installed && isIos(),
    install: async () => {
      if (!deferredPrompt) return false
      const e = deferredPrompt
      await e.prompt()
      const { outcome } = await e.userChoice
      deferredPrompt = null
      emit()
      return outcome === 'accepted'
    },
  }
}

// ------------------------------------------------------------------ web push

/** Push needs a service worker (production builds) and the Push API (iOS: only in the Home Screen app). */
export function pushSupported(): boolean {
  return import.meta.env.PROD && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
}

export function pushPermission(): NotificationPermission {
  return 'Notification' in window ? Notification.permission : 'denied'
}

function base64UrlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const b64 = (value + '='.repeat((4 - (value.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(b64)
  const out = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out
}

function sameKey(a: ArrayBuffer | null | undefined, b: Uint8Array): boolean {
  if (!a || a.byteLength !== b.length) return false
  const x = new Uint8Array(a)
  return x.every((v, i) => v === b[i])
}

function toBody(sub: PushSubscription) {
  const json = sub.toJSON()
  return { endpoint: sub.endpoint, keys: { p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '' } }
}

/** This browser's current push subscription, if any. */
export async function currentPushSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null
  const reg = await navigator.serviceWorker.getRegistration('/')
  return reg ? reg.pushManager.getSubscription() : null
}

/** Ask for permission, subscribe with the platform key and register the device with Lead Orbit. */
export async function enablePush(publicKey: string): Promise<PushSubscription> {
  if (!pushSupported()) throw new Error('Push notifications are not supported in this browser.')
  const permission = await Notification.requestPermission()
  if (permission !== 'granted') {
    throw new Error(
      permission === 'denied'
        ? 'Notifications are blocked for Lead Orbit. Allow them in your browser or phone settings, then try again.'
        : 'Notifications were not allowed.',
    )
  }
  const reg = await navigator.serviceWorker.ready
  const key = base64UrlToBytes(publicKey)
  let sub = await reg.pushManager.getSubscription()
  if (sub && !sameKey(sub.options.applicationServerKey, key)) {
    await sub.unsubscribe() // made with an older key: it can't receive our pushes
    sub = null
  }
  sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })
  await userApi.pushSubscribe(toBody(sub))
  return sub
}

/** Re-send an existing subscription (the browser may have rotated it, or it was cleaned up server-side). */
export async function syncPush(sub: PushSubscription): Promise<void> {
  await userApi.pushSubscribe(toBody(sub))
}

/** Stop push on this device: tell Lead Orbit, then drop the browser subscription. */
export async function disablePush(): Promise<void> {
  const sub = await currentPushSubscription()
  if (!sub) return
  try {
    await userApi.pushUnsubscribe(sub.endpoint)
  } finally {
    await sub.unsubscribe()
  }
}

/** On sign-out: this device must stop receiving the user's alerts (shared phones). Best effort, never blocks long. */
export async function disablePushOnSignOut(): Promise<void> {
  try {
    await Promise.race([disablePush(), new Promise((resolve) => setTimeout(resolve, 3000))])
  } catch {
    /* signing out matters more */
  }
}
