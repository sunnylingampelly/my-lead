import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { Page } from '@/types/api'

/** Newest database backup (the Docker backup service or scripts/backup_db.py) and its copy in S3. */
export interface BackupStatus {
  configured_dir: boolean
  count: number
  last_backup_at: string | null
  last_backup_file: string | null
  last_backup_bytes: number | null
  age_hours: number | null
  stale: boolean
  last_run_ok?: boolean | null
  last_run_error?: string | null
  files_backups?: number
  offsite_configured?: boolean
  offsite?: { at: number; ok: boolean; kept?: number; uploaded?: number; error?: string } | null
  /** The newest restore test: the backup loaded into a throwaway MySQL server and checked. */
  verify?: BackupVerify | null
  verify_stale?: boolean
}

export interface BackupVerify {
  ok: boolean
  at?: string
  file?: string
  seconds?: number
  tables?: number
  schema_version?: string
  organizations?: number
  users?: number
  files_checked?: boolean
  error?: string | null
  age_days?: number | null
}

/** A platform key (Admin > Keys). The value itself is never sent to the browser, only a hint of its end. */
export interface PlatformKey {
  name: string
  label: string
  group: string
  help: string
  public: boolean
  testable: boolean
  source: 'dashboard' | 'env' | 'unset'
  hint: string | null
  env_set: boolean
  updated_at: string | null
  updated_by: string | null
  error: string | null
}

export interface PlatformKeys {
  items: PlatformKey[]
  server_only: string[]
  refresh_seconds: number
  mfa_enabled: boolean
  mfa_required: boolean
}

export interface KeyAuth { password: string; code?: string }

/** Background jobs and operations alerts. */
export interface OpsStatus {
  heartbeat_age_minutes: number | null
  jobs_stalled: boolean
  alerts_enabled: boolean
  alert_recipients: number
  sentry: boolean
  recent_alerts: { at: number; key: string; title: string; detail: string; severity: string }[]
}

export interface AdminOverview {
  organizations: number
  suspended_organizations: number
  users: number
  applications: number
  contacts: number
  last_24h: { emails: number; texts: number; calls: number; journeys: number; webhooks: Record<string, number> }
  failed_runs: number
  wallet_balances: Record<string, number>
  communication_mode: string
}

export interface AdminOrg {
  id: string
  name: string
  slug: string
  country: string | null
  status: 'active' | 'suspended'
  created_at: string
  members: number
  applications: number
  wallet: { currency: string; balance: number } | null
  health: OrgHealth | null
}

/** Signals a customer is doing fine or slipping away. */
export interface OrgHealth {
  label: 'healthy' | 'at_risk' | 'inactive'
  reasons: string[]
  last_active_at: string | null
  usage_30d: number
  failed_payments_30d: number
  open_tickets: number
  low_balance: boolean
}

export interface AdminOrgDetail extends Omit<AdminOrg, 'members' | 'applications' | 'wallet'> {
  industry: string | null
  website: string | null
  members: { id: string; name: string; email: string; role: string }[]
  applications: { id: string; name: string; country: string | null; created_at: string }[]
  wallet: { currency: string; balance: number; available: number; held: number }
  transactions: { id: string; type: string; amount: number; description: string; balance_after: number; created_at: string }[]
}

export interface AdminUser {
  id: string
  name: string
  email: string
  is_active: boolean
  is_platform_admin: boolean
  email_verified: boolean
  organizations: number
  last_login_at: string | null
  created_at: string
}

export interface AdminWebhook {
  id: string
  provider: string
  channel: string
  event_type: string | null
  status: string
  error: string | null
  received_at: string
  processed_at: string | null
}

/** Money per currency (never added across currencies). */
export interface MoneyTotals {
  count: number
  collected: number
  credited: number
  tax: number
}

export interface PaymentsSummary {
  days: number
  all_time: Record<string, MoneyTotals>
  this_month: Record<string, MoneyTotals>
  period: Record<string, MoneyTotals>
  counts: { pending: number; paid: number; failed: number; expired: number }
  success_rate: number | null
  paying_organizations: number
  daily: Record<string, { date: string; amount: number }[]>
}

export interface AdminPayment {
  id: string
  provider: string
  status: 'pending' | 'paid' | 'failed' | 'expired'
  amount: number
  tax_amount: number
  gross_amount: number
  currency: string
  paid_at: string | null
  created_at: string
  failure_reason: string | null
  invoice_id: string | null
  invoice_number: string | null
  method_label: string | null
  method_detail: string | null
  provider_payment_id: string | null
  provider_name: string
  provider_ref: string | null
  organization_id: string
  organization: string
  paid_by: { name: string | null; email: string | null }
  razorpay_fee: number | null
  international: boolean
  refunded_amount: number
}

export interface PaymentRefund {
  id: string
  payment_id: string
  provider: string
  provider_name: string
  amount: number
  wallet_amount: number
  currency: string
  status: 'pending' | 'success' | 'failed'
  provider_status: string | null
  reason: string
  failure_reason: string | null
  refund_reference: string
  provider_refund_id: string | null
  allow_negative: boolean
  arn: string | null
  document: { id: string; number: string; doc_type: string; label: string } | null
  created_at: string
  processed_at: string | null
}

export interface RefundOptions {
  can_refund: boolean
  blocked_reason: string | null
  remaining: number
  refunded: number
  wallet_balance: number | null
  refundable_balance: number | null
  non_refundable_credit: number | null
  credit_ratio: number
  window_ends: string | null
}

export interface AdminPaymentDetail extends AdminPayment {
  checkout_url: string | null
  buyer: Record<string, string | null> | null
  tax: { treatment: string | null; rate: number | string | null; cgst: number | string | null; sgst: number | string | null; igst: number | string | null; place_of_supply: string | null }
  payer_contact: string | null
  callback_verified: boolean | null
  synced_at: string | null
  invoice: { id: string; number: string; issued_at: string; total: number; tax: number; emailed_at: string | null } | null
  wallet_credit: { id: string; amount: number; balance_after: number; created_at: string } | null
  webhooks: { id: string; event_type: string | null; status: string; error: string | null; received_at: string }[]
  refunds: PaymentRefund[]
  refund: RefundOptions
}

export type PaymentFilters = { status?: string; currency?: string; search?: string; from?: string; to?: string; provider?: string }

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)
const params = (p: object) => ({ params: Object.fromEntries(Object.entries(p).filter(([, v]) => v)) })

export interface AdminAgencyDomain {
  id: string
  domain: string
  status: 'pending' | 'active' | 'failed' | 'suspended'
  error: string | null
  verified_at: string | null
  last_checked_at: string | null
}

export interface AdminAgency {
  id: string
  name: string
  status: string
  owner_email: string | null
  subscription_status: string
  client_slots: number | null
  current_period_end: string | null
  clients: number
  client_logins: number
  spend_month: number
  currency: string | null
  balance: number | null
  brand_name: string | null
  domains: AdminAgencyDomain[]
}

export const adminApi = {
  agencies: () => data(http.get<{ agencies: AdminAgency[]; totals: { agencies: number; clients: number; domains_active: number } }>('/admin/agencies')),
  setAgencyDomain: (id: string, action: 'suspend' | 'restore', reason: string) =>
    data(http.post<AdminAgencyDomain>(`/admin/agency-domains/${id}/${action}`, { reason })),
  overview: () => data(http.get<AdminOverview>('/admin/overview')),
  settings: () => data(http.get<Record<string, unknown> & { providers: Record<string, Record<string, boolean>>; pricing: Record<string, unknown>; backups?: BackupStatus; ops?: OpsStatus }>('/admin/settings')),
  backupNow: () => data(http.post<{ requested: boolean }>('/admin/ops/backup-now')),
  verifyBackup: () => data(http.post<{ requested: boolean }>('/admin/ops/verify-backup')),
  keys: () => data(http.get<PlatformKeys>('/admin/keys')),
  setKey: (name: string, body: KeyAuth & { value: string }) => data(http.put<PlatformKey>(`/admin/keys/${name}`, body)),
  removeKey: (name: string, body: KeyAuth) => data(http.post<PlatformKey>(`/admin/keys/${name}/remove`, body)),
  testKey: (name: string, value?: string) => data(http.post<{ ok: boolean; message: string }>(`/admin/keys/${name}/test`, { value: value || null })),
  testAlert: () => data(http.post<{ recipients: number }>('/admin/ops/test-alert')),
  orgs: (p: { page: number; page_size: number; search?: string; status?: string }) => data(http.get<Page<AdminOrg>>('/admin/organizations', params(p))),
  org: (id: string) => data(http.get<AdminOrgDetail>(`/admin/organizations/${id}`)),
  setOrgStatus: (id: string, action: 'suspend' | 'reactivate', reason: string) => data(http.post<AdminOrgDetail>(`/admin/organizations/${id}/${action}`, { reason })),
  adjustWallet: (id: string, body: { kind: string; amount: string; reason: string }) =>
    data(http.post<{ balance: number; currency: string }>(`/admin/organizations/${id}/wallet`, { ...body, idempotency_key: crypto.randomUUID() })),
  users: (p: { page: number; page_size: number; search?: string }) => data(http.get<Page<AdminUser>>('/admin/users', params(p))),
  setUserActive: (id: string, action: 'suspend' | 'reactivate', reason: string) => data(http.post(`/admin/users/${id}/${action}`, { reason })),
  webhooks: (p: { page: number; page_size: number; status?: string; provider?: string }) => data(http.get<Page<AdminWebhook>>('/admin/webhooks', params(p))),
  retryWebhook: (id: string) => data(http.post<{ status: string }>(`/admin/webhooks/${id}/retry`)),
  paymentsSummary: (days: number) => data(http.get<PaymentsSummary>('/admin/payments/summary', { params: { days } })),
  payments: (p: { page: number; page_size: number } & PaymentFilters) => data(http.get<Page<AdminPayment>>('/admin/payments', params(p))),
  payment: (id: string) => data(http.get<AdminPaymentDetail>(`/admin/payments/${id}`)),
  syncPayment: (id: string) => data(http.post<{ before: string; status: string; provider: string; payment: AdminPaymentDetail }>(`/admin/payments/${id}/sync`)),
  resendInvoice: (id: string) => data(http.post<{ invoice_number: string; to: string | null }>(`/admin/payments/${id}/resend-invoice`)),
  paymentsCsvUrl: (f: PaymentFilters) => `/admin/payments/export.csv?${new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][])}`,
  invoicePdfUrl: (id: string) => `/admin/invoices/${id}.pdf`,
  refundPayment: (id: string, body: { amount: string; reason: string; allow_negative_balance: boolean }) =>
    data(http.post<{ refund: PaymentRefund; payment: AdminPaymentDetail }>(`/admin/payments/${id}/refunds`, body)),
  syncRefund: (id: string) => data(http.post<{ before: string; status: string; payment: AdminPaymentDetail }>(`/admin/refunds/${id}/sync`)),
}

export interface StaffMember {
  id: string
  name: string
  email: string
  role: 'super_admin' | 'support'
  is_active: boolean
  last_login_at: string | null
}

export interface SupportSession {
  id: string
  organization_id: string
  organization: string
  user: string
  reason: string
  created_at: string
  expires_at: string
  active: boolean
}

export const staffApi = {
  list: () => data(http.get<StaffMember[]>('/admin/staff')),
  add: (email: string, role: string) => data(http.post<StaffMember>('/admin/staff', { email, role })),
  change: (id: string, role: string) => data(http.patch<StaffMember>(`/admin/staff/${id}`, { role })),
  remove: (id: string) => data(http.delete(`/admin/staff/${id}`)),
  sessions: (mine = false) => data(http.get<SupportSession[]>('/admin/support-sessions', { params: mine ? { mine: true } : {} })),
  startSession: (orgId: string, reason: string, minutes: number) => data(http.post<SupportSession>(`/admin/organizations/${orgId}/support-session`, { reason, minutes })),
  endSession: (id: string) => data(http.post(`/admin/support-sessions/${id}/end`)),
}

export const useStaff = () => useQuery({ queryKey: ['admin', 'staff'], queryFn: staffApi.list })
export const useSupportSessions = (mine = false) => useQuery({ queryKey: ['admin', 'sessions', mine], queryFn: () => staffApi.sessions(mine), refetchInterval: 30_000 })
export const useAdminAgencies = () => useQuery({ queryKey: ['admin', 'agencies'], queryFn: adminApi.agencies })
export const useAdminOverview = () => useQuery({ queryKey: ['admin', 'overview'], queryFn: adminApi.overview })
export const useAdminSettings = () => useQuery({ queryKey: ['admin', 'settings'], queryFn: adminApi.settings })
export const useAdminKeys = () => useQuery({ queryKey: ['admin', 'keys'], queryFn: adminApi.keys })
export const useAdminOrgs = (p: { page: number; page_size: number; search?: string; status?: string }) =>
  useQuery({ queryKey: ['admin', 'orgs', p], queryFn: () => adminApi.orgs(p), placeholderData: keepPreviousData })
export const useAdminOrg = (id: string | null) => useQuery({ queryKey: ['admin', 'org', id], queryFn: () => adminApi.org(id!), enabled: !!id })
export const useAdminUsers = (p: { page: number; page_size: number; search?: string }) =>
  useQuery({ queryKey: ['admin', 'users', p], queryFn: () => adminApi.users(p), placeholderData: keepPreviousData })
export const useAdminWebhooks = (p: { page: number; page_size: number; status?: string; provider?: string }) =>
  useQuery({ queryKey: ['admin', 'webhooks', p], queryFn: () => adminApi.webhooks(p), placeholderData: keepPreviousData })
