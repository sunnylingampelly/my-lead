/** Lead sources: inbound lead webhooks (JustDial, IndiaMART, Google Ads lead forms, Zapier/Make, websites). */

export type LeadSourceKind = 'generic' | 'facebook' | 'google_ads' | 'justdial' | 'indiamart' | '99acres' | 'magicbricks' | 'housing' | 'zapier'

export interface LeadSource {
  id: string
  name: string
  kind: LeadSourceKind
  enabled: boolean
  /** The secret webhook URL. Null for people who can't manage lead sources. */
  url: string | null
  /** Google Ads lead forms only: the key Google sends back as `google_key`. */
  verify_key: string | null
  field_mapping: Record<string, string>
  tag_ids: string[]
  owner_id: string | null
  notify_user_ids: string[]
  last_received_at: string | null
  received_count: number
  error_count: number
  created_at: string
  updated_at: string
  /** IndiaMART sources only: pulling leads with the Lead Manager CRM key. */
  pull: LeadSourcePull | null
  /** Facebook & Instagram lead ads sources only: the connected Facebook Page. */
  facebook?: FacebookPageInfo | null
}

export interface FacebookPageInfo {
  /** The server reads real Facebook Pages (Meta keys set); otherwise only a test Page can be connected. */
  live: boolean
  connected: boolean
  status: 'not_connected' | 'pending' | 'connected' | 'disconnected' | 'error'
  page_id: string | null
  page_name: string | null
  simulated: boolean
  /** Lead forms to accept; empty = every form on the Page. */
  form_ids: string[]
  last_error: string | null
  last_lead_at: string | null
  polled_until: string | null
  /** Signed in with Facebook and several Pages to choose from. */
  choosing_page: boolean
}

export interface FacebookPageChoice {
  id: string
  name: string
  in_use: boolean
}

export interface FacebookForm {
  id: string
  name: string
  status: string | null
}

export interface LeadSourcePull {
  has_key: boolean
  /** "••••abcd"; null for people who can't manage lead sources. The key itself is never returned. */
  key_hint: string | null
  enabled: boolean
  status: 'ok' | 'error' | 'rate_limited' | 'paused' | null
  error: string | null
  last_pulled_at: string | null
  pulled_until: string | null
  next_pull_at: string | null
  interval_minutes: number
}

export interface PullSettingsUpdate {
  key?: string
  enabled?: boolean
  clear_key?: boolean
}

export interface PullRun {
  status: 'ok' | 'error' | 'rate_limited' | 'paused'
  message: string
  created: number
  updated: number
  duplicates: number
  failed: number
  source: LeadSource
}

export interface LeadSourceUpdate {
  name?: string
  enabled?: boolean
  field_mapping?: Record<string, string>
  tag_ids?: string[]
  owner_id?: string | null
  clear_owner?: boolean
  notify_user_ids?: string[]
  verify_key?: string
}

export interface LeadDelivery {
  id: string
  status: 'ok' | 'error' | 'rejected'
  message: string | null
  outcome: 'created' | 'updated' | 'duplicate' | null
  is_test: boolean
  payload: unknown
  contact_id: string | null
  contact_name: string | null
  created_at: string
}

interface Person {
  id: string
  full_name: string | null
  email: string
}

export interface LeadSourcesMeta {
  kinds: { key: LeadSourceKind; name: string }[]
  targets: string[]
  custom_fields: { key: string; label: string }[]
  tags: { id: string; name: string }[]
  owners: Person[]
  team: Person[]
  usage: { used: number; limit: number | null }
}
