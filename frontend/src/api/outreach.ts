/** Outreach: cold email sequences to prospects, sent only from your own mailboxes (signed in with Microsoft or Google,
 * or SMTP + IMAP with an app password), with caps, warm-up, send windows, review before sending, unsubscribe and do-not-contact. */
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type MailboxProvider = 'gmail' | 'zoho_in' | 'zoho_com' | 'outlook' | 'hostinger' | 'godaddy' | 'custom'
export type Security = 'ssl' | 'starttls'

export interface MailboxPreset {
  key: MailboxProvider
  label: string
  smtp_host: string
  smtp_port: number
  smtp_security: Security
  imap_host: string
  imap_port: number
  imap_security: Security
  help: string
}

export interface OutreachMeta {
  enabled: boolean
  presets: MailboxPreset[]
  variables: { key: string; label: string }[]
  limits: { default_daily_cap: number; max_daily_cap: number; warmup_start: number; warmup_step: number; min_delay_seconds: number; max_delay_seconds: number }
  acknowledgement: { accepted: boolean; accepted_at: string | null; by: string | null; version: string | null }
  statement: string
  legal_note: string
  tracking_note: string
  ai_simulated: boolean
  /** Starter's cold outbound allowance (null on Pro). */
  plan_limits: { mailboxes: number | null; sequences: number | null; emails_per_day: number | null; emails_left_today: number | null; prospects_per_month: number | null; prospects_left: number | null } | null
  skip_reasons: Record<string, string>
  oauth: {
    microsoft: { available: boolean; admin_consent_url: string | null }
    google: { available: boolean }
    inbound_ready: boolean
  }
}

export type MailboxAuth = 'password' | 'microsoft' | 'google'

export interface Mailbox {
  id: string
  email: string
  from_name: string
  provider: MailboxProvider
  auth_type: MailboxAuth
  /** The account signed in with Microsoft or Google (the From address). */
  account: string | null
  connected_at: string | null
  needs_reconnect: boolean
  /** mailbox: read by Lead Orbit; inbound: through the platform's inbound domain; missing: can't be tracked. */
  reply_tracking: 'mailbox' | 'inbound' | 'missing'
  forward_replies: boolean
  /** Server settings: only for app-password mailboxes (null when signed in with Microsoft or Google). */
  smtp_host: string | null
  smtp_port: number | null
  smtp_security: Security | null
  imap_host: string | null
  imap_port: number | null
  imap_security: Security | null
  username: string | null
  has_password: boolean
  has_oauth: boolean
  daily_cap: number
  cap_today: number
  sent_24h: number
  warmup: boolean
  warmup_started_at: string | null
  min_delay_seconds: number
  max_delay_seconds: number
  signature: string | null
  footer: string | null
  status: 'active' | 'paused' | 'error'
  paused_reason: string | null
  last_error: string | null
  last_tested_at: string | null
  last_sent_at: string | null
  last_checked_at: string | null
  created_at: string
}

export interface MailboxInput {
  provider: MailboxProvider
  email: string
  username?: string | null
  password: string
  from_name: string
  smtp_host: string
  smtp_port: number
  smtp_security: Security
  imap_host: string
  imap_port: number
  imap_security: Security
  daily_cap: number
  warmup: boolean
  min_delay_seconds: number
  max_delay_seconds: number
  signature?: string | null
  footer?: string | null
}

export interface ProtocolResult {
  ok: boolean
  kind: string | null
  error: string | null
  detail: string | null
}
export interface TestResult {
  ok: boolean
  smtp: ProtocolResult
  imap: ProtocolResult
}

export interface SequenceStep {
  subject: string
  subject_b?: string
  body: string
  delay_days: number
}

export type EnrollmentStatus = 'queued' | 'pending_approval' | 'active' | 'needs_attention' | 'replied' | 'bounced' | 'unsubscribed' | 'completed' | 'stopped' | 'failed'

export interface SequenceStats {
  enrolled: number
  by_status: Partial<Record<EnrollmentStatus, number>>
  sent: number
  contacted: number
  replied: number
  interested: number
  bounced: number
  unsubscribed: number
  pending_approval: number
  needs_attention: number
  reply_rate: number
  opens: null
}

export interface Sequence {
  id: string
  name: string
  status: 'draft' | 'active' | 'paused' | 'completed'
  steps: SequenceStep[]
  mailbox_ids: string[]
  timezone: string
  send_days: number[]
  window_start: string
  window_end: string
  window_label: string
  include_guessed: boolean
  review_first: boolean
  ai_classify: boolean
  footer: string | null
  launched_at: string | null
  created_at: string
  updated_at: string
  stats: SequenceStats
}

export type SequenceInput = Partial<Pick<Sequence, 'name' | 'steps' | 'mailbox_ids' | 'timezone' | 'send_days' | 'window_start' | 'window_end' | 'include_guessed' | 'review_first' | 'ai_classify' | 'footer'>>

export interface RenderedStep {
  step: number
  subject: string
  body: string
  missing: string[]
  text: string
  from: { email: string; name: string } | null
  to: string
  delay_days: number
}

export interface Enrollment {
  id: string
  sequence_id: string
  email: string
  status: EnrollmentStatus
  name: string | null
  title: string | null
  company: { id: string; name: string; domain: string | null } | null
  person_id: string
  current_step: number
  next_send_at: string | null
  last_sent_at: string | null
  mailbox: { id: string; email: string } | null
  personal_line: string | null
  personal_line_status: 'none' | 'pending' | 'ready' | 'failed'
  attention: string | null
  stop_reason: string | null
  replied_at: string | null
  reply_class: 'interested' | 'not_interested' | 'out_of_office' | 'unsubscribe' | 'other' | null
  contact_id: string | null
  approved_at: string | null
  guessed: boolean
  created_at: string
  preview?: RenderedStep | null
}

export interface EnrollmentDetail extends Enrollment {
  steps: RenderedStep[]
  messages: { id: string; step: number; subject: string | null; status: string; error: string | null; sent_at: string | null; to: string }[]
  replies: { id: string; kind: string; classification: string | null; subject: string | null; body: string; received_at: string; thread_id: string | null }[]
}

export interface AddResult {
  added: number
  skipped: Record<string, number>
  skipped_total: number
  needs_attention: number
  dry_run: boolean
  reasons: Record<string, string>
}

export interface AddInput {
  person_ids?: string[]
  company_ids?: string[]
  search_id?: string
  all_people?: boolean
  dry_run?: boolean
}

export interface ResultTotals {
  sent: number
  contacted: number
  replied: number
  reply_rate: number
  interested: number
  not_interested: number
  unsubscribe_requests: number
  other_replies: number
  out_of_office: number
  bounced: number
  bounce_rate: number
  unsubscribed: number
  unsubscribe_rate: number
}

/** GET /outreach/results: counted from what was really sent and received. Opens are not tracked. */
export interface OutreachResults {
  days: number
  from: string
  to: string
  timezone: string
  sequence: { id: string; name: string } | null
  totals: ResultTotals
  previous: ResultTotals | null
  daily: { date: string; sent: number; replies: number }[]
  steps: { step: number; subject: string | null; subject_b: string | null; sent: number; replied: number; bounced: number; reply_rate: number; variants: SubjectVariant[] | null }[]
  best_step: number | null
  sequences: ({ id: string; name: string; status: Sequence['status']; steps: number } & ResultTotals)[]
  mailboxes: { id: string; email: string; auth_type: string; status: string; daily_cap: number; sent: number; bounced: number; bounce_rate: number; replied: number; health: 'new' | 'good' | 'warning' | 'serious' }[]
  recent_replies: { id: string; received_at: string; classification: string; subject: string | null; thread_id: string | null; name: string | null; company: string | null; sequence: string | null }[]
  opens_tracked: false
}

export interface SubjectVariant { variant: 'A' | 'B'; sent: number; replied: number; reply_rate: number; winner: boolean }

export type DnsStatus = 'pass' | 'missing' | 'wrong' | 'error' | 'warn'
export interface DnsRecordCheck { key: string; label: string; type: string; host: string; status: DnsStatus; expected: string | null; found: string[]; detail: string; required: boolean }
export interface MailboxDns {
  mailbox_id: string
  domain: string
  provider: string | null
  provider_label: string | null
  status: 'healthy' | 'partial' | 'at_risk' | 'error' | 'free_mail' | 'disabled'
  records: DnsRecordCheck[]
  dmarc_policy: string | null
  checked_at: string | null
}

export const outreachApi = (appId: string) => {
  const b = `/apps/${appId}/outreach`
  return {
    meta: () => data(http.get<OutreachMeta>(`${b}/meta`)),
    results: (days: number, sequenceId?: string) => data(http.get<OutreachResults>(`${b}/results`, { params: { days, sequence_id: sequenceId || undefined } })),
    mailboxes: () => data(http.get<Mailbox[]>(`${b}/mailboxes`)),
    testSettings: (body: MailboxInput) => data(http.post<TestResult>(`${b}/mailboxes/test`, body)),
    createMailbox: (body: MailboxInput & { skip_test?: boolean }) => data(http.post<Mailbox>(`${b}/mailboxes`, body)),
    oauthStart: (provider: 'microsoft' | 'google', mailboxId?: string) =>
      data(http.post<{ url: string }>(`${b}/mailboxes/oauth/${provider}/start`, { mailbox_id: mailboxId ?? null })),
    updateMailbox: (id: string, body: Partial<MailboxInput> & { status?: 'active' | 'paused'; forward_replies?: boolean }) => data(http.patch<Mailbox & { test: TestResult | null }>(`${b}/mailboxes/${id}`, body)),
    testMailbox: (id: string) => data(http.post<TestResult>(`${b}/mailboxes/${id}/test`)),
    mailboxDns: (id: string, opts: { force?: boolean; selector?: string } = {}) =>
      data(http.get<MailboxDns>(`${b}/mailboxes/${id}/dns`, { params: { force: opts.force || undefined, selector: opts.selector || undefined } })),
    deleteMailbox: (id: string) => http.delete(`${b}/mailboxes/${id}`),
    sequences: () => data(http.get<Sequence[]>(`${b}/sequences`)),
    sequence: (id: string) => data(http.get<Sequence>(`${b}/sequences/${id}`)),
    createSequence: (body: SequenceInput & { name: string }) => data(http.post<Sequence>(`${b}/sequences`, body)),
    updateSequence: (id: string, body: SequenceInput) => data(http.patch<Sequence>(`${b}/sequences/${id}`, body)),
    deleteSequence: (id: string) => http.delete(`${b}/sequences/${id}`),
    launch: (id: string, acknowledge: boolean) => data(http.post<Sequence>(`${b}/sequences/${id}/launch`, { acknowledge })),
    pause: (id: string) => data(http.post<Sequence>(`${b}/sequences/${id}/pause`)),
    resume: (id: string) => data(http.post<Sequence>(`${b}/sequences/${id}/resume`)),
    preview: (id: string, enrollmentId?: string) => data(http.get<{ enrollment: Enrollment | null; steps: RenderedStep[]; sample?: boolean }>(`${b}/sequences/${id}/preview`, { params: enrollmentId ? { enrollment_id: enrollmentId } : {} })),
    add: (id: string, body: AddInput) => data(http.post<AddResult>(`${b}/sequences/${id}/enrollments`, body)),
    enrollments: (id: string, params: { status?: string; q?: string; page: number; page_size: number }) =>
      data(http.get<{ items: Enrollment[]; total: number; page: number; page_size: number }>(`${b}/sequences/${id}/enrollments`, { params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== '')) })),
    approvals: (id: string) => data(http.get<{ items: Enrollment[]; total: number }>(`${b}/sequences/${id}/approvals`)),
    approveAll: (id: string, ids?: string[]) => data(http.post<{ approved: number; needs_attention: number }>(`${b}/sequences/${id}/approve-all`, { enrollment_ids: ids ?? null })),
    personalLines: (id: string, ids?: string[]) => data(http.post<{ queued: number }>(`${b}/sequences/${id}/personal-lines`, ids ? { enrollment_ids: ids } : undefined)),
    enrollment: (id: string) => data(http.get<EnrollmentDetail>(`${b}/enrollments/${id}`)),
    updateEnrollment: (id: string, body: { personal_line?: string | null; subject?: string | null; body?: string | null }) => data(http.patch<EnrollmentDetail>(`${b}/enrollments/${id}`, body)),
    approve: (id: string) => data(http.post<EnrollmentDetail>(`${b}/enrollments/${id}/approve`)),
    skip: (id: string) => data(http.post<EnrollmentDetail>(`${b}/enrollments/${id}/skip`)),
    stop: (id: string) => data(http.post<EnrollmentDetail>(`${b}/enrollments/${id}/stop`)),
    resumeEnrollment: (id: string) => data(http.post<EnrollmentDetail>(`${b}/enrollments/${id}/resume`)),
    remove: (id: string) => http.delete(`${b}/enrollments/${id}`),
  }
}

export const oqk = {
  all: (appId: string) => ['outreach', appId] as const,
  meta: (appId: string) => ['outreach', appId, 'meta'] as const,
  results: (appId: string, days: number, sequenceId: string) => ['outreach', appId, 'results', days, sequenceId] as const,
  mailboxes: (appId: string) => ['outreach', appId, 'mailboxes'] as const,
  sequences: (appId: string) => ['outreach', appId, 'sequences'] as const,
  sequence: (appId: string, id: string) => ['outreach', appId, 'sequence', id] as const,
  enrollments: (appId: string, id: string, f: object) => ['outreach', appId, 'sequence', id, 'enrollments', f] as const,
  approvals: (appId: string, id: string) => ['outreach', appId, 'sequence', id, 'approvals'] as const,
  enrollment: (appId: string, id: string) => ['outreach', appId, 'enrollment', id] as const,
}

export const useOutreachResults = (appId: string, days: number, sequenceId: string) =>
  useQuery({ queryKey: oqk.results(appId, days, sequenceId), queryFn: () => outreachApi(appId).results(days, sequenceId), placeholderData: keepPreviousData, refetchInterval: 60_000 })
export const useOutreachMeta = (appId: string) => useQuery({ queryKey: oqk.meta(appId), queryFn: () => outreachApi(appId).meta() })
export const useMailboxes = (appId: string) => useQuery({ queryKey: oqk.mailboxes(appId), queryFn: () => outreachApi(appId).mailboxes() })
export const useSequences = (appId: string) => useQuery({ queryKey: oqk.sequences(appId), queryFn: () => outreachApi(appId).sequences() })
export const useSequence = (appId: string, id: string) =>
  useQuery({ queryKey: oqk.sequence(appId, id), queryFn: () => outreachApi(appId).sequence(id), refetchInterval: (q) => (q.state.data?.status === 'active' ? 30_000 : false) })
export const useEnrollments = (appId: string, id: string, f: { status?: string; q?: string; page: number; page_size: number }) =>
  useQuery({ queryKey: oqk.enrollments(appId, id, f), queryFn: () => outreachApi(appId).enrollments(id, f), placeholderData: keepPreviousData })
export const useApprovals = (appId: string, id: string) => useQuery({ queryKey: oqk.approvals(appId, id), queryFn: () => outreachApi(appId).approvals(id) })
export const useEnrollment = (appId: string, id: string | null) =>
  useQuery({
    queryKey: oqk.enrollment(appId, id ?? ''),
    queryFn: () => outreachApi(appId).enrollment(id!),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.personal_line_status === 'pending' ? 3000 : false),
  })

export const ENROLLMENT_STATUS: Record<EnrollmentStatus, { label: string; variant: 'success' | 'warning' | 'secondary' | 'destructive' | 'default' | 'outline' }> = {
  queued: { label: 'Waiting for launch', variant: 'secondary' },
  pending_approval: { label: 'Needs review', variant: 'warning' },
  active: { label: 'In sequence', variant: 'default' },
  needs_attention: { label: 'Needs attention', variant: 'warning' },
  replied: { label: 'Replied', variant: 'success' },
  bounced: { label: 'Bounced', variant: 'destructive' },
  unsubscribed: { label: 'Unsubscribed', variant: 'destructive' },
  completed: { label: 'Finished', variant: 'secondary' },
  stopped: { label: 'Stopped', variant: 'outline' },
  failed: { label: 'Failed', variant: 'destructive' },
}

export const SEQUENCE_STATUS: Record<Sequence['status'], { label: string; variant: 'success' | 'warning' | 'secondary' | 'outline' }> = {
  draft: { label: 'Draft', variant: 'secondary' },
  active: { label: 'Sending', variant: 'success' },
  paused: { label: 'Paused', variant: 'warning' },
  completed: { label: 'Finished', variant: 'outline' },
}
