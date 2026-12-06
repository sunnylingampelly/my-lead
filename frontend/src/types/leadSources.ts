/** Lead sources: inbound lead webhooks (JustDial, IndiaMART, Google Ads lead forms, Zapier/Make, websites). */

export type LeadSourceKind = 'generic' | 'google_ads' | 'justdial' | 'indiamart' | '99acres' | 'magicbricks' | 'housing' | 'zapier'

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
  outcome: 'created' | 'updated' | null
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
