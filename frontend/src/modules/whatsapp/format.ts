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
  return { header: t.header?.text ?? null, body: t.body, footer: t.footer, buttons: t.buttons }
}
