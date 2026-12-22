/** Labels and helpers for WhatsApp templates and variables (no components, so pages hot-reload cleanly). */
import type { WaTemplate, WaTemplateStatus, WaVariables } from '@/types/whatsapp'

export const TEMPLATE_STATUS: Record<WaTemplateStatus, { label: string; variant: 'secondary' | 'warning' | 'success' | 'destructive' | 'outline' }> = {
  draft: { label: 'Draft', variant: 'secondary' },
  pending: { label: 'In review', variant: 'warning' },
  approved: { label: 'Approved', variant: 'success' },
  rejected: { label: 'Rejected', variant: 'destructive' },
  paused: { label: 'Paused by Meta', variant: 'warning' },
  disabled: { label: 'Disabled', variant: 'destructive' },
}

export const CATEGORY_LABEL: Record<string, string> = { MARKETING: 'Marketing', UTILITY: 'Utility' }

/** Contact fields a variable can take (backend: services/whatsapp/templates.FIELDS). */
export const CONTACT_FIELDS: [string, string][] = [
  ['first_name', 'First name'],
  ['last_name', 'Last name'],
  ['full_name', 'Full name'],
  ['company', 'Company'],
  ['city', 'City'],
  ['email', 'Email'],
  ['phone', 'Phone'],
]

export const MESSAGE_STATUS_LABEL: Record<string, string> = {
  queued: 'Waiting',
  sending: 'Sending',
  sent: 'Sent',
  delivered: 'Delivered',
  read: 'Read',
  failed: 'Failed',
  skipped: 'Skipped',
}

const VAR_RE = /\{\{\s*(\d+)\s*\}\}/g

/** How many variables a body uses ({{1}}..{{n}}). */
export function variableCount(body: string): number {
  let max = 0
  for (const m of body.matchAll(VAR_RE)) max = Math.max(max, Number(m[1]))
  return max
}

/** The body with each {{n}} replaced by values[n-1] (left as is when there is no value). */
export function fillBody(body: string, values: (string | undefined)[]): string {
  return body.replace(VAR_RE, (all, n: string) => values[Number(n) - 1] || all)
}

/** Example values for the preview: a field shows its fallback (or the field name), fixed text shows itself. */
export function previewValues(count: number, vars: WaVariables, examples?: string[]): string[] {
  return Array.from({ length: count }, (_, i) => {
    const v = vars[String(i + 1)]
    if (v && 'text' in v) return v.text || examples?.[i] || ''
    if (v && 'field' in v) return examples?.[i] || `[${CONTACT_FIELDS.find(([k]) => k === v.field)?.[1] ?? v.field}]`
    return examples?.[i] ?? ''
  })
}

/** Every variable filled (a field, or non-empty fixed text). */
export function variablesComplete(count: number, vars: WaVariables): boolean {
  for (let i = 1; i <= count; i++) {
    const v = vars[String(i)]
    if (!v) return false
    if ('text' in v && !v.text.trim()) return false
    if ('field' in v && !v.field) return false
  }
  return true
}

/** Default mapping: {{1}} is the first name (fallback "there"), the rest fixed text to fill in. */
export function defaultVariables(count: number, current: WaVariables = {}): WaVariables {
  const out: WaVariables = {}
  for (let i = 1; i <= count; i++) out[String(i)] = current[String(i)] ?? (i === 1 ? { field: 'first_name', fallback: 'there' } : { text: '' })
  return out
}

export function templatePreviewProps(t: WaTemplate) {
  const h = t.header
  return {
    header: h?.type === 'TEXT' ? h.text : null,
    media: h && h.type !== 'TEXT' ? { type: h.type, filename: h.filename, templateId: t.id, version: `${h.filename}:${h.size}` } : null,
    body: t.body,
    footer: t.footer,
    buttons: t.buttons,
  }
}

// ------------------------------------------------------------------ WhatsApp-style times and avatars

const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()

/** HH:MM, like the time inside a WhatsApp bubble. */
export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

/** The chat list's time column: today → HH:MM, yesterday → "Yesterday", this week → weekday, older → date. */
export function listTime(iso: string): string {
  const d = new Date(iso)
  const now = new Date()
  if (sameDay(d, now)) return clockTime(iso)
  const y = new Date(now)
  y.setDate(now.getDate() - 1)
  if (sameDay(d, y)) return 'Yesterday'
  if (now.getTime() - d.getTime() < 6 * 86400000) return d.toLocaleDateString([], { weekday: 'long' })
  return d.toLocaleDateString([], { day: '2-digit', month: '2-digit', year: 'numeric' })
}

/** The centered pill between days in a chat: "Today", "Yesterday" or the date. */
export function dayLabel(iso: string): string {
  const d = new Date(iso)
  const now = new Date()
  if (sameDay(d, now)) return 'Today'
  const y = new Date(now)
  y.setDate(now.getDate() - 1)
  if (sameDay(d, y)) return 'Yesterday'
  return d.toLocaleDateString([], { day: 'numeric', month: 'long', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' })
}

export function dayKey(iso: string): string {
  const d = new Date(iso)
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}

const AVATAR_COLORS = ['#25D366', '#34B7F1', '#7E57C2', '#EC407A', '#FF7043', '#26A69A', '#5C6BC0', '#8D6E63', '#FFA000', '#00897B']

export function initials(name: string): string {
  const parts = name.replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return '#'
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

export function avatarColor(seed: string): string {
  let h = 0
  for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return AVATAR_COLORS[h % AVATAR_COLORS.length]
}

/** WhatsApp's chat wallpaper: a faint doodle pattern (inline SVG, no image files). */
export const WALLPAPER_LIGHT =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120' viewBox='0 0 120 120'%3E%3Cg fill='none' stroke='%23000' stroke-opacity='.045' stroke-width='1.4'%3E%3Ccircle cx='18' cy='20' r='7'/%3E%3Cpath d='M60 12l6 10H54z'/%3E%3Crect x='92' y='14' width='14' height='10' rx='3'/%3E%3Cpath d='M14 62c6-6 12 6 18 0'/%3E%3Ccircle cx='64' cy='60' r='4'/%3E%3Cpath d='M96 54v14M89 61h14'/%3E%3Cpath d='M16 100l8-6 8 6-8 6z'/%3E%3Cpath d='M56 98c0-5 8-5 8 0s-8 9-8 9-8-4-8-9 8-5 8 0'/%3E%3Ccircle cx='100' cy='100' r='6'/%3E%3C/g%3E%3C/svg%3E\")"
export const WALLPAPER_DARK = WALLPAPER_LIGHT.replace("stroke='%23000' stroke-opacity='.045'", "stroke='%23fff' stroke-opacity='.035'")
