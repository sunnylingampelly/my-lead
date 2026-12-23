export type RoleKey =
  | 'owner'
  | 'admin'
  | 'application_manager'
  | 'campaign_manager'
  | 'sales_rep'
  | 'analyst'
  | 'viewer'
  | 'client'
  | 'platform_support'

export interface User {
  id: string
  email: string
  full_name: string
  timezone: string
  email_verified: boolean
  is_platform_admin: boolean
  platform_role?: 'super_admin' | 'support' | null
  last_organization_id: string | null
  last_application_id: string | null
  created_at: string
  mfa_enabled?: boolean
  /** False for accounts created with Google until a password is set. */
  has_password?: boolean
  google_linked?: boolean
  /** An organization this user owns/administers requires two-factor and it isn't set up yet. */
  mfa_setup_required?: boolean
  /** Platform super-admins without two-factor. */
  mfa_recommended?: boolean
}

export interface AuthResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  user: User
}

/** /auth/login answer for accounts with two-factor on: finish with authApi.loginMfa. */
export interface MfaChallenge {
  mfa_required: true
  code: 'MFA_REQUIRED'
  mfa_token: string
  expires_in: number
}

export interface MfaStatus {
  enabled: boolean
  enabled_at: string | null
  recovery_codes_remaining: number
  required_by_organization: boolean
  recommended: boolean
}

export type EmailAlertCategoryKey = 'leads' | 'tasks' | 'chat' | 'privacy' | 'billing'

export interface EmailAlertCategory {
  key: EmailAlertCategoryKey
  label: string
  description: string
  enabled: boolean
}

export interface EmailAlertPrefs {
  categories: EmailAlertCategory[]
}

/** Web push: available when the platform has VAPID keys; categories are the push switches (separate from email). */
export interface PushStatus {
  configured: boolean
  public_key: string | null
  categories: EmailAlertCategory[]
}

export interface PushSubscriptionBody {
  endpoint: string
  keys: { p256dh: string; auth: string }
}

export interface MfaSetup {
  secret: string
  otpauth_uri: string
  qr_data_uri: string | null
}

export interface DataRequest {
  id: string
  kind: 'export' | 'erasure'
  status: string
  contact_id: string
  subject_label: string | null
  application_id: string
  application_name: string | null
  requested_by_id: string | null
  requested_by_name: string | null
  details: Record<string, number>
  created_at: string
  completed_at: string | null
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface Organization {
  id: string
  name: string
  slug: string
  status: 'active' | 'suspended'
  industry: string | null
  website: string | null
  country: string | null
  created_at: string
  role: RoleKey
  role_label: string
  permissions: string[]
  application_count: number
  require_mfa_admins?: boolean
  /** This owner/admin must set up two-factor before org admin actions work. */
  mfa_setup_required?: boolean
  /** Set when platform staff see this organization through a read-only support session. */
  support_access_expires_at?: string | null
  /** The organization is on the Agency plan (Clients dashboard, client logins, budgets). */
  is_agency?: boolean
}

export interface Application {
  id: string
  organization_id: string
  /** Agencies: 'client' is a client's workspace, 'own' the organization's own. */
  kind?: 'client' | 'own'
  /** An agency's client on hold: paused (nothing is sent) or archived (read only). */
  client_status?: 'active' | 'paused' | 'archived'
  name: string
  slug: string
  description: string | null
  color: string
  timezone: string
  default_country: string | null
  status: string
  created_at: string
  updated_at: string
  role: RoleKey
  permissions: string[]
  /** WhatsApp is switched on for this server (otherwise it is shown as coming soon). */
  whatsapp_enabled?: boolean
  /** Facebook & Instagram lead ads are switched on (otherwise shown as coming soon). */
  lead_ads_enabled?: boolean
  /** Messenger & Instagram DMs are switched on (otherwise shown as coming soon). */
  social_dms_enabled?: boolean
  /** AI calls (VOICE_ENABLED). Off: shown as "coming soon". */
  voice_enabled?: boolean
  /** What the business wants Lead Orbit for, chosen at setup; null/absent = show every module. */
  goals?: GoalKey[] | null
}

export interface ApplicationSettings {
  contact_identity_rule: 'email' | 'phone' | 'email_or_phone'
  default_email_provider: string
  default_sms_provider: string
  default_voice_provider: string
  quiet_hours_start: string
  quiet_hours_end: string
  business_name: string | null
  business_address: string | null
}

export interface Member {
  id: string
  user: { id: string; email: string; full_name: string }
  role: RoleKey
  role_label: string
  application_ids: string[]
  created_at: string
  /** A custom role (Pro); `role` is then its base role (viewer or sales_rep). */
  custom_role?: { id: string; name: string } | null
}

export interface Invitation {
  id: string
  email: string
  role: RoleKey
  role_label: string
  application_ids: string[]
  status: 'pending' | 'accepted' | 'revoked' | 'expired'
  expires_at: string
  created_at: string
  invited_by_name: string | null
  /** Delivery of the invitation email; "simulated" means platform email is not switched on. */
  email_status: 'queued' | 'sent' | 'failed' | 'simulated' | null
  email_error: string | null
  email_sent_at: string | null
  link_shared: boolean
}

export interface InvitationPreview {
  organization_name: string
  email: string
  role: RoleKey
  role_label: string
  expires_at: string
  status: Invitation['status']
  account_exists: boolean
}

export interface RoleInfo {
  key: RoleKey
  name: string
  description: string
  rank: number
  is_org_wide: boolean
  permissions: string[]
  assignable: boolean
}

export interface AppMember {
  user_id: string
  full_name: string
  email: string
  org_role: RoleKey
  app_role: RoleKey | null
  effective_role: RoleKey
  access: 'org_wide' | 'explicit'
}

export interface AuditLog {
  id: string
  action: string
  summary: string | null
  target_type: string | null
  target_id: string | null
  application_id: string | null
  actor_name: string | null
  created_at: string
}

export interface SessionInfo {
  id: string
  user_agent: string | null
  ip_address: string | null
  created_at: string
  last_used_at: string | null
  expires_at: string
  current: boolean
}

/** A getting-started step computed by the backend from real records, in dependency order. */
export interface ChecklistItem {
  key: string
  label: string
  done: boolean
  href: string
  cta: string
  /** False when the viewer's role cannot do this step. */
  available: boolean
  optional: boolean
  detail: string | null
}

export interface ProvidersStatus {
  communication_mode: string
  simulation: boolean
  providers: { email: Record<string, boolean>; sms: Record<string, boolean>; voice: Record<string, boolean> }
}

export interface DashboardData {
  application: { id: string; name: string; timezone: string; created_at: string }
  your_role: RoleKey
  team: { with_access: number; organization_members: number; pending_invitations: number }
  checklist: ChecklistItem[]
  recent_activity: {
    id: string
    action: string
    summary: string | null
    actor_name: string | null
    target_type: string | null
    target_id: string | null
    href: string | null
    created_at: string
  }[]
  channels: Record<'audience' | 'email' | 'voice', { count_30d: number; ready: boolean; setup_href: string; coming_soon?: boolean }>
  modules: Record<string, boolean>
  is_org_wide_role: boolean
  segment_count: number
  audience: import('./audience').AudienceOverview | null
  /** The current user hid the getting-started checklist (stored on the server, per user and application). */
  checklist_hidden?: boolean
  /** Industry pack key (chosen in onboarding, or suggested by the signup industry). */
  industry?: string | null
  /** Sample records from onboarding are present (they can be removed in one click). */
  sample_data?: boolean
}

export type OnboardingItemKey =
  | 'pipeline'
  | 'contact_fields'
  | 'form'
  | 'chatbot'
  | 'booking_page'
  | 'workflows'
  | 'lead_sources'
  | 'email_sequence'
  | 'voice_agent'

/** What a business wants Lead Orbit for (backend services/onboarding/packs.GOALS). */
export type GoalKey = 'leads' | 'follow_up' | 'email' | 'calls' | 'bookings' | 'chat'

export interface OnboardingPackItem {
  key: OnboardingItemKey
  label: string
  title: string
  details: string[]
  note: string | null
}

export interface SampleDataCounts {
  present: boolean
  contacts: number
  deals: number
  tasks: number
}

export interface OnboardingOverview {
  industry: string | null
  suggested_industry: string
  industries: { key: string; label: string }[]
  goals: GoalKey[]
  goal_options: { key: GoalKey; label: string; hint: string }[]
  /** Pack items preselected for each goal; items not listed suit every business. */
  item_goals: Partial<Record<OnboardingItemKey, GoalKey[]>>
  packs: Record<string, OnboardingPackItem[]>
  applied_items: OnboardingItemKey[]
  applied_at: string | null
  website: string | null
  plan: string
  /** Room left on the plan; null = unlimited. */
  room: Record<'lead_sources' | 'contact_fields' | 'workflows' | 'booking_pages' | 'chatbots' | 'lead_forms' | 'voice_agents', number | null>
  sample: SampleDataCounts
  can_apply: boolean
}

export interface OnboardingResult {
  key: OnboardingItemKey
  label: string
  status: 'created' | 'updated' | 'exists' | 'skipped' | 'partial'
  created: string[]
  existing: string[]
  skipped: string[]
}

export interface OnboardingApplyResponse {
  industry: string
  goals: GoalKey[]
  results: OnboardingResult[]
  sample: SampleDataCounts
}

export interface MailboxItem {
  id: string
  to: string
  from: string
  subject: string
  created_at: string
  text: string
  html: string
}
