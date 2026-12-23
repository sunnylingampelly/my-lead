import { useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type BudgetMode = 'warn' | 'stop'

export interface ClientBudget {
  budget: number
  mode: BudgetMode
  spent: number
  left: number
  percent: number
  reached: boolean
}

export interface ClientFlag {
  key: 'budget_reached' | 'budget_80' | 'no_leads' | 'waiting' | 'no_login' | 'paused'
  level: 'error' | 'warning' | 'info'
  label: string
}

export interface ClientRow {
  id: string
  name: string
  color: string
  kind: 'client' | 'own'
  client_company: string | null
  client_contact_email: string | null
  created_at: string
  leads_7d: number
  leads_30d: number
  last_lead_at: string | null
  waiting_conversations: number
  bookings_30d: number
  calls_30d: number
  deals_won_30d: number
  won_value_30d: number
  won_currency: string | null
  spend_month: number
  client_logins: number
  invitations_pending: number
  budget: ClientBudget | null
  markup_pct: number | null
  retainer_amount: number | null
  flags: ClientFlag[]
  /** active, paused (nothing is sent; forms and chat still collect leads) or archived (read only). */
  client_status?: ClientStatus
  paused_at?: string | null
  archived_at?: string | null
  /** An archived client is deleted on this date unless restored. */
  deletes_on?: string | null
}

export type ClientStatus = 'active' | 'paused' | 'archived'
export type ClientLifecycleAction = 'pause' | 'resume' | 'archive' | 'restore'

export interface ClientLifecycleResult {
  id: string
  client_status: ClientStatus
  deletes_on: string | null
  paused?: Record<string, number>
  resumed?: Record<string, number>
  not_resumed?: { kind: string; id: string; name: string | null; reason: string }[]
}

export interface ClientTotals {
  leads_7d: number
  leads_30d: number
  waiting_conversations: number
  bookings_30d: number
  calls_30d: number
  deals_won_30d: number
  spend_month: number
  clients: number
  needs_attention: number
}

export interface ClientsDashboard {
  currency: string
  plan: string
  can_manage: boolean
  /** AI calls switched on (VOICE_ENABLED); off, calls are "coming soon" and left out. */
  voice_enabled?: boolean
  clients: ClientRow[]
  own: ClientRow[]
  /** Archived clients: read only, not counted toward the plan, deleted 90 days after archiving. */
  archived?: ClientRow[]
  limits: { applications: number | null; client_logins: number | null }
  usage: { applications: number; client_logins: number }
  totals: ClientTotals
}

export interface ClientCreate {
  name: string
  client_company?: string | null
  client_contact_email?: string | null
  color?: string
  timezone?: string
  default_country?: string | null
  budget_monthly?: number | null
  budget_mode?: BudgetMode
  invite?: boolean
  template_id?: string | null
  setup_pack?: string | null
}

/** What applying a template or setup pack added, and what still needs connecting by hand. */
export interface SetupResult {
  application_id: string
  added: Record<string, number>
  todo: { label: string; link: string }[]
  template?: string
  pack?: string
}

export interface AppTemplate {
  id: string
  name: string
  description: string | null
  summary: Record<string, number>
  source_application_id: string | null
  size_bytes: number
  created_at: string
}

export interface TemplateList {
  templates: AppTemplate[]
  setup_packs: { key: string; label: string }[]
}

export type ReportSection = 'leads' | 'response' | 'conversations' | 'bookings' | 'calls' | 'email' | 'deals' | 'ad_spend'

export interface ReportData {
  workspace: string
  client_company: string | null
  frequency: 'weekly' | 'monthly'
  start: string
  end: string
  timezone: string
  sections: ReportSection[]
  leads?: { total: number; previous: number; change: number | null; by_source: { label: string; count: number }[]; by_form: { label: string; count: number }[] }
  response?: { median_minutes: number | null; responded: number; leads: number }
  conversations?: { chats: number; chat_leads: number; resolved_by_bot: number }
  bookings?: { booked: number; held: number; no_show: number; cancelled: number }
  calls?: { calls: number; answered: number; minutes: number }
  email?: { sent: number; delivered: number; open_rate: number | null; click_rate: number | null }
  deals?: { won: number; won_amount: number; currency: string; created: number; win_rate: number | null; change: number | null }
  ad_spend?: { amount: number; currency: string | null; cost_per_lead: number | null }
}

export interface PublicReport extends ReportData {
  from: { name: string; logo_url: string | null; color: string | null; support_email: string | null; white_label: boolean }
}

export interface ReportSettings {
  application_id: string
  exists: boolean
  enabled: boolean
  frequency: 'weekly' | 'monthly'
  recipient_user_ids: string[]
  extra_emails: string[]
  sections: ReportSection[]
  ad_spend: number | null
  ad_spend_currency: string | null
  last_sent_at: string | null
  next_run_at: string | null
  share_url: string | null
  share_expires_at: string | null
  people: { id: string; name: string; email: string; client: boolean }[]
  all_sections: { key: ReportSection; label: string }[]
  preview?: ReportData
}

export interface BrandSettings {
  exists: boolean
  name: string
  logo_url: string | null
  logo_dark_url: string | null
  favicon_url: string | null
  primary_color: string
  support_email: string | null
  support_url: string | null
  app_url: string
}

export type BrandImageKind = 'logo' | 'logo_dark' | 'favicon'

export interface AgencyDomain {
  id: string
  domain: string
  status: 'pending' | 'active' | 'failed' | 'suspended'
  error: string | null
  verified_at: string | null
  last_checked_at: string | null
  /** Verified and actually served by the web server (not just DNS-verified). */
  live?: boolean
  records: { type: 'CNAME' | 'TXT'; name: string; value: string }[]
  url: string
}

export interface ReportUpdate {
  enabled?: boolean
  frequency?: 'weekly' | 'monthly'
  recipient_user_ids?: string[]
  extra_emails?: string[]
  sections?: ReportSection[]
  ad_spend?: number | null
}

export interface ClientUpdate {
  kind?: 'client' | 'own'
  client_company?: string | null
  client_contact_email?: string | null
  budget_monthly?: number | null
  budget_mode?: BudgetMode
  markup_pct?: number | null
  retainer_amount?: number | null
}

/** Moving a workspace between an agency and its client: "out" hands a client over, "in" joins an agency. */
export interface ClientTransfer {
  id: string
  direction: 'out' | 'in'
  email: string
  status: 'pending' | 'done' | 'cancelled'
  application_id: string
  application_name: string | null
  from_organization_id: string
  from_organization_name: string | null
  expires_at: string
  created_at: string
  completed_at: string | null
}

export interface TransferPreview extends ClientTransfer {
  counts: { contacts: number; deals: number; forms: number; conversations: number }
  targets: { id: string; name: string }[]
  can_create_organization: boolean
}

export interface BillResult {
  quote: { id: string; number: string; total: number; currency: string }
  deal_id: string
  application_id: string
}

export interface StatementRow {
  id: string
  name: string
  kind: 'client' | 'own'
  client_company: string | null
  by_channel: Record<string, number>
  total: number
}

export interface Statement {
  month: string
  currency: string
  rows: StatementRow[]
  total: number
}

export const agencyApi = {
  clients: (orgId: string) => data<ClientsDashboard>(http.get(`/organizations/${orgId}/agency/clients`)),
  create: (orgId: string, body: ClientCreate) =>
    data<{ id: string; name: string; invitation: unknown; setup: SetupResult | null }>(http.post(`/organizations/${orgId}/agency/clients`, body)),
  update: (orgId: string, appId: string, body: ClientUpdate) =>
    data<unknown>(http.patch(`/organizations/${orgId}/agency/clients/${appId}`, body)),
  statement: (orgId: string, month: string) =>
    data<Statement>(http.get(`/organizations/${orgId}/agency/statement`, { params: { month } })),
  lifecycle: (orgId: string, appId: string, action: ClientLifecycleAction) =>
    data<ClientLifecycleResult>(http.post(`/organizations/${orgId}/agency/clients/${appId}/lifecycle/${action}`)),

  templates: (orgId: string) => data<TemplateList>(http.get(`/organizations/${orgId}/agency/templates`)),
  saveTemplate: (orgId: string, body: { application_id: string; name: string; description?: string | null }) =>
    data<AppTemplate>(http.post(`/organizations/${orgId}/agency/templates`, body)),
  renameTemplate: (orgId: string, id: string, body: { name: string; description?: string | null }) =>
    data<AppTemplate>(http.patch(`/organizations/${orgId}/agency/templates/${id}`, body)),
  deleteTemplate: (orgId: string, id: string) => http.delete(`/organizations/${orgId}/agency/templates/${id}`),
  applyTemplate: (orgId: string, id: string, applicationId: string) =>
    data<SetupResult>(http.post(`/organizations/${orgId}/agency/templates/${id}/apply`, { application_id: applicationId })),

  report: (orgId: string, appId: string) => data<ReportSettings>(http.get(reportPath(orgId, appId))),
  updateReport: (orgId: string, appId: string, body: ReportUpdate) => data<ReportSettings>(http.put(reportPath(orgId, appId), body)),
  shareReport: (orgId: string, appId: string) => data<ReportSettings>(http.post(`${reportPath(orgId, appId)}/share`)),
  unshareReport: (orgId: string, appId: string) => data<ReportSettings>(http.delete(`${reportPath(orgId, appId)}/share`)),
  sendReport: (orgId: string, appId: string) =>
    data<ReportSettings & { sent_to: number }>(http.post(`${reportPath(orgId, appId)}/send`)),
  brand: (orgId: string) => data<BrandSettings>(http.get(`/organizations/${orgId}/agency/brand`)),
  updateBrand: (orgId: string, body: Partial<Pick<BrandSettings, 'name' | 'primary_color' | 'support_email' | 'support_url'>>) =>
    data<BrandSettings>(http.put(`/organizations/${orgId}/agency/brand`, body)),
  uploadBrandImage: (orgId: string, kind: BrandImageKind, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return data<BrandSettings>(http.post(`/organizations/${orgId}/agency/brand/images/${kind}`, form))
  },
  removeBrandImage: (orgId: string, kind: BrandImageKind) => data<BrandSettings>(http.delete(`/organizations/${orgId}/agency/brand/images/${kind}`)),
  domains: (orgId: string) => data<{ domains: AgencyDomain[]; target: string; max: number }>(http.get(`/organizations/${orgId}/agency/domains`)),
  addDomain: (orgId: string, domain: string) => data<AgencyDomain>(http.post(`/organizations/${orgId}/agency/domains`, { domain })),
  checkDomain: (orgId: string, id: string) => data<AgencyDomain>(http.post(`/organizations/${orgId}/agency/domains/${id}/check`)),
  removeDomain: (orgId: string, id: string) => http.delete(`/organizations/${orgId}/agency/domains/${id}`),
  handover: (orgId: string, appId: string) =>
    data<{ transfer: ClientTransfer | null }>(http.get(`/organizations/${orgId}/agency/clients/${appId}/handover`)),
  startHandover: (orgId: string, appId: string, email: string) =>
    data<ClientTransfer>(http.post(`/organizations/${orgId}/agency/clients/${appId}/handover`, { email })),
  cancelHandover: (orgId: string, appId: string) => http.delete(`/organizations/${orgId}/agency/clients/${appId}/handover`),
  agencyInvite: (orgId: string, appId: string) =>
    data<{ transfer: ClientTransfer | null }>(http.get(`/organizations/${orgId}/applications/${appId}/agency-invite`)),
  startAgencyInvite: (orgId: string, appId: string, email: string) =>
    data<ClientTransfer>(http.post(`/organizations/${orgId}/applications/${appId}/agency-invite`, { email })),
  cancelAgencyInvite: (orgId: string, appId: string) => http.delete(`/organizations/${orgId}/applications/${appId}/agency-invite`),
  transfer: (token: string) => data<TransferPreview>(http.get(`/transfers/${encodeURIComponent(token)}`)),
  acceptTransfer: (token: string, body: { organization_id?: string; new_organization_name?: string }) =>
    data<{ organization_id: string; application_id: string }>(http.post(`/transfers/${encodeURIComponent(token)}/accept`, body)),
  bill: (orgId: string, appId: string, month: string) =>
    data<BillResult>(http.post(`/organizations/${orgId}/agency/clients/${appId}/bill`, { month })),
  publicReport: (token: string) => data<PublicReport>(http.get(`/public/reports/${encodeURIComponent(token)}`)),
}

const reportPath = (orgId: string, appId: string) => `/organizations/${orgId}/agency/clients/${appId}/report`

export const aqk = {
  clients: (orgId: string) => ['agency', orgId, 'clients'] as const,
  statement: (orgId: string, month: string) => ['agency', orgId, 'statement', month] as const,
  templates: (orgId: string) => ['agency', orgId, 'templates'] as const,
  report: (orgId: string, appId: string) => ['agency', orgId, 'report', appId] as const,
  brand: (orgId: string) => ['agency', orgId, 'brand'] as const,
  domains: (orgId: string) => ['agency', orgId, 'domains'] as const,
}

export const useBrand = (orgId: string, enabled = true) =>
  useQuery({ queryKey: aqk.brand(orgId), queryFn: () => agencyApi.brand(orgId), enabled })

export const useDomains = (orgId: string, enabled = true) =>
  useQuery({
    queryKey: aqk.domains(orgId),
    queryFn: () => agencyApi.domains(orgId),
    enabled,
    // A verified address goes live a few minutes later (the server sets it up): look again until it has.
    refetchInterval: (q) => (q.state.data?.domains.some((d) => d.status === 'active' && !d.live) ? 30_000 : false),
  })

export const useTemplates = (orgId: string, enabled = true) =>
  useQuery({ queryKey: aqk.templates(orgId), queryFn: () => agencyApi.templates(orgId), enabled })

export const useClientReport = (orgId: string, appId: string | null) =>
  useQuery({ queryKey: aqk.report(orgId, appId ?? ''), queryFn: () => agencyApi.report(orgId, appId!), enabled: !!appId })

export const useClients = (orgId: string, enabled = true) =>
  useQuery({ queryKey: aqk.clients(orgId), queryFn: () => agencyApi.clients(orgId), enabled })

export const useStatement = (orgId: string, month: string, enabled = true) =>
  useQuery({ queryKey: aqk.statement(orgId, month), queryFn: () => agencyApi.statement(orgId, month), enabled })
