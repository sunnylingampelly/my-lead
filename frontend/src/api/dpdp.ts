/** DPDP (India's Digital Personal Data Protection Act 2023 / Rules 2025): privacy notice settings, the consent
 * ledger, privacy requests and the public Manage my data page. */
import { http } from './client'

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type ConsentPurpose = 'marketing_email' | 'marketing_calls' | 'whatsapp' | 'processing_for_service'
export const PURPOSE_LABEL: Record<string, string> = {
  marketing_email: 'Marketing emails',
  marketing_calls: 'Marketing calls',
  whatsapp: 'WhatsApp messages',
  processing_for_service: 'Using details to provide the service',
  marketing_sms: 'Marketing SMS',
  guardian_consent: 'Parent or guardian consent (under 18)',
}

export interface PrivacySettings {
  application_id: string
  public_key: string
  manage_url: string
  notice_url: string | null
  notice_text: string | null
  notice_version: string
  contact_name: string | null
  contact_email: string | null
  request_due_days: number
  max_due_days: number
  retention_enabled: boolean
  retention_months: number
  retention_notice_hours: number
  updated_at: string
}

export type PrivacySettingsInput = Partial<Pick<PrivacySettings, 'notice_url' | 'notice_text' | 'notice_version'
  | 'contact_name' | 'contact_email' | 'request_due_days' | 'retention_enabled' | 'retention_months'>>

export interface ReadinessItem { key: string; label: string; detail: string; done: boolean | null }

export interface ConsentEvent {
  id: string
  purpose: string
  purpose_label: string
  action: 'given' | 'withdrawn' | 'updated'
  source: string
  source_ref: string | null
  source_label: string | null
  notice_version: string | null
  consent_text: string | null
  user_agent: string | null
  ip_recorded: boolean
  actor_type: 'contact' | 'staff' | 'system'
  actor_name: string | null
  created_at: string
}

export type RequestKind = 'access' | 'correction' | 'erasure' | 'grievance' | 'nomination' | 'withdrawal'
export type RequestStatus = 'open' | 'in_progress' | 'completed' | 'rejected'

export interface PrivacyRequestItem {
  id: string
  kind: RequestKind
  kind_label: string
  status: RequestStatus
  source: string
  contact_id: string | null
  subject_label: string | null
  message: string | null
  resolution_note: string | null
  due_at: string
  resolved_at: string | null
  overdue: boolean
  /** Whole days until due (open requests not yet overdue). */
  days_left?: number | null
  handled_by_name: string | null
  created_at: string
  updated_at: string
  events?: { id: string; action: string; note: string | null; actor_type: string; actor_name: string | null; created_at: string }[]
}

export type BreachStep = 'contained' | 'principals_notified' | 'board_notified' | 'board_report' | 'closed'

export interface Breach {
  id: string
  title: string
  description: string | null
  detected_at: string
  occurred_at: string | null
  data_categories: string[]
  people_affected: number | null
  consequences: string | null
  measures: string | null
  status: 'open' | 'reported' | 'closed'
  deadline: string
  hours_left: number | null
  overdue: boolean
  steps: { key: BreachStep; label: string; done_at: string | null }[]
  created_by_name: string | null
  created_at: string
  updated_at: string
  board_report?: string
  people_notice?: string
}

export type BreachInput = Partial<Pick<Breach, 'title' | 'description' | 'detected_at' | 'occurred_at' | 'data_categories' | 'people_affected' | 'consequences' | 'measures'>>

export interface RequestPage { items: PrivacyRequestItem[]; total: number; page: number; page_size: number }

export const dpdpApi = (appId: string) => {
  const b = `/apps/${appId}/privacy`
  return {
    settings: () => data(http.get<PrivacySettings>(`${b}/settings`)),
    updateSettings: (body: PrivacySettingsInput) => data(http.put<PrivacySettings>(`${b}/settings`, body)),
    readiness: () => data(http.get<{ items: ReadinessItem[]; settings: PrivacySettings }>(`${b}/readiness`)),
    requests: (params: { status?: RequestStatus; page?: number; page_size?: number }) =>
      data(http.get<RequestPage>(`${b}/requests`, { params })),
    request: (id: string) => data(http.get<PrivacyRequestItem>(`${b}/requests/${id}`)),
    setStatus: (id: string, status: RequestStatus, note?: string) =>
      data(http.post<PrivacyRequestItem>(`${b}/requests/${id}/status`, { status, note: note || null })),
    addNote: (id: string, note: string) => data(http.post<PrivacyRequestItem>(`${b}/requests/${id}/notes`, { note })),
    fulfilErasure: (id: string, confirm: string) =>
      data(http.post<PrivacyRequestItem>(`${b}/requests/${id}/fulfil-erasure`, { confirm })),
    breaches: () => data(http.get<{ items: Breach[]; categories: Record<string, string>; report_hours: number }>(`${b}/breaches`)),
    breach: (id: string) => data(http.get<Breach>(`${b}/breaches/${id}`)),
    createBreach: (body: BreachInput) => data(http.post<Breach>(`${b}/breaches`, body)),
    updateBreach: (id: string, body: BreachInput) => data(http.patch<Breach>(`${b}/breaches/${id}`, body)),
    breachStep: (id: string, step: BreachStep, done = true) => data(http.post<Breach>(`${b}/breaches/${id}/steps`, { step, done })),
    ledger: (contactId: string) => data(http.get<ConsentEvent[]>(`/apps/${appId}/contacts/${contactId}/consent-ledger`)),
  }
}

export const dpaTemplateUrl = (orgId: string) => `/organizations/${orgId}/dpa-template`

// ------------------------------------------------------------------ public Manage my data page

export interface PortalInfo {
  business: string
  notice_url: string | null
  notice_text: string | null
  notice_version: string
  contact_name: string | null
  contact_email: string | null
  request_due_days: number
  purposes: { key: ConsentPurpose; label: string }[]
  request_kinds: { key: 'correction' | 'erasure' | 'grievance' | 'nomination'; label: string }[]
}

export interface PortalConsent { purpose: ConsentPurpose; label: string; state: 'given' | 'withdrawn' | 'not_given'; since: string | null }

export interface PortalSummary {
  profile: { label: string; value: string }[]
  custom_fields: { label: string; value: unknown }[]
  held: { label: string; count: number }[]
  consents: PortalConsent[]
  requests: { id: string; kind: string; kind_label: string; status: string; created_at: string; due_at: string }[]
}

export const portalApi = (key: string) => {
  const b = `/public/privacy/${encodeURIComponent(key)}`
  const h = (session: string) => ({ headers: { 'X-Privacy-Session': session } })
  return {
    info: () => data(http.get<PortalInfo>(b)),
    start: (identifier: string) => data(http.post<{ verification_id: string; message: string }>(`${b}/start`, { identifier })),
    verify: (verification_id: string, code: string) =>
      data(http.post<{ session: string; expires_in: number }>(`${b}/verify`, { verification_id, code })),
    me: (session: string) => data(http.get<PortalSummary>(`${b}/me`, h(session))),
    exportBlob: (session: string) => http.get(`${b}/me/export`, { ...h(session), responseType: 'blob' }).then((r) => r.data as Blob),
    withdraw: (session: string, purpose: ConsentPurpose) =>
      data(http.post<{ consents: PortalConsent[] }>(`${b}/me/withdraw`, { purpose }, h(session))),
    request: (session: string, kind: string, message: string) =>
      data(http.post<{ id: string; status: string; due_at: string }>(`${b}/me/requests`, { kind, message }, h(session))),
  }
}
