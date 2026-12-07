import { useSyncExternalStore } from 'react'
import { appApi } from '@/api/services'

/**
 * Per-application "Hide checklist" flag, shared by the dashboard card and the sidebar's setup pill.
 * The server keeps it per user (so it follows them to other devices); localStorage is a cache so the sidebar
 * knows straight away, before the dashboard has loaded.
 */
const key = (appId: string) => `sc-checklist-hidden-${appId}`
const EVENT = 'sc-checklist-hidden'

function read(appId: string): boolean {
  try {
    return localStorage.getItem(key(appId)) === '1'
  } catch {
    return false
  }
}

function store(appId: string, hidden: boolean) {
  try {
    if (hidden) localStorage.setItem(key(appId), '1')
    else localStorage.removeItem(key(appId))
  } catch {
    /* storage unavailable: the flag lasts for this page view only */
  }
  memory.set(appId, hidden)
  window.dispatchEvent(new Event(EVENT))
}

/** Hide or show the checklist, and save the choice on the server. */
export function setChecklistHidden(appId: string, hidden: boolean) {
  store(appId, hidden)
  appApi.setChecklistHidden(appId, hidden).catch(() => {
    /* offline or no access: the local choice still applies on this device */
  })
}

/** Take the server's value (from the dashboard data) without saving it back. */
export function syncChecklistHidden(appId: string, hidden: boolean) {
  if ((memory.get(appId) ?? read(appId)) !== hidden) store(appId, hidden)
}

// Fallback when storage throws, so hiding still works until reload.
const memory = new Map<string, boolean>()

function subscribe(cb: () => void) {
  window.addEventListener(EVENT, cb)
  window.addEventListener('storage', cb)
  return () => {
    window.removeEventListener(EVENT, cb)
    window.removeEventListener('storage', cb)
  }
}

export function useChecklistHidden(appId: string | undefined): boolean {
  return useSyncExternalStore(subscribe, () => (appId ? memory.get(appId) ?? read(appId) : false))
}

/** Anchor of the checklist card on the dashboard. */
export const CHECKLIST_ANCHOR = 'getting-started'
