/** WhatsApp (Meta Cloud API) shapes, as returned by /apps/{id}/whatsapp (backend/app/services/whatsapp). */

export interface WaAccount {
  id: string
  display_phone: string | null
  verified_name: string | null
  quality_rating: string | null
  messaging_limit: string | null
  status: 'connected' | 'disconnected' | string
  /** A test number that never reaches Meta. */
  simulated: boolean
  waba_id: string
  connected_by: string | null
  connected_at: string
  last_error: string | null
}

export interface WaStatus {
  /** WhatsApp is switched on for this server. */
  enabled: boolean
  /** The server has Meta's app keys (real numbers can be connected). */
  configured: boolean
  /** Messages really go to Meta (test numbers are then not allowed). */
  live: boolean
  connected: boolean
  account: WaAccount | null
  webhook_url: string
}

export type WaTemplateStatus = 'draft' | 'pending' | 'approved' | 'rejected' | 'paused' | 'disabled'
export type WaCategory = 'MARKETING' | 'UTILITY'

export type WaButton =
  | { type: 'QUICK_REPLY'; text: string }
  | { type: 'URL'; text: string; url: string }
  | { type: 'PHONE_NUMBER'; text: string; phone: string }

export interface WaTemplate {
  id: string
  name: string
  language: string
  language_label: string
  category: WaCategory
  status: WaTemplateStatus
  rejected_reason: string | null
  header: WaTemplateHeader | null
  body: string
  footer: string | null
  buttons: WaButton[]
  examples: string[]
  variable_count: number
  submitted_at: string | null
  updated_at: string
}

export type WaMediaFormat = 'IMAGE' | 'VIDEO' | 'DOCUMENT'

/** A template's header: bold text, or a photo, MP4 video or PDF shown above the message. */
export type WaTemplateHeader = { type: 'TEXT'; text: string } | { type: WaMediaFormat; filename: string; mime_type: string; size: number }

/** An uploaded header file, waiting to be saved into a template (the token is valid for a day). */
export interface WaHeaderUpload {
  token: string
  type: WaMediaFormat
  filename: string
  mime_type: string
  size: number
}

export interface WaTemplateInput {
  name: string
  language: string
  category: WaCategory
  /** Text header; "" removes the header when editing. */
  header: string | null
  /** A photo, video or PDF header: the token from uploadHeaderMedia (instead of a text header). */
  header_media?: string | null
  body: string
  footer: string | null
  buttons: WaButton[]
  examples: string[]
  submit?: boolean
}

/** How one {{n}} is filled per person: a contact field (with a fallback) or fixed text. */
export type WaVariable = { field: string; fallback?: string } | { text: string }
export type WaVariables = Record<string, WaVariable>

export interface WaConversation {
  id: string
  wa_id: string
  phone: string
  profile_name: string | null
  contact: { id: string; name: string | null; whatsapp_consent: boolean; opted_out: boolean } | null
  status: 'open' | 'closed'
  assignee: { id: string; name: string } | null
  preview: string | null
  unread: number
  last_message_at: string | null
  /** Free-form replies are allowed (they wrote in the last 24 hours). */
  window_open: boolean
  window_closes_at: string | null
}

export type WaMessageStatus = 'queued' | 'sending' | 'sent' | 'delivered' | 'read' | 'failed' | 'received' | 'skipped'

export interface WaMessage {
  id: string
  direction: 'in' | 'out'
  kind: string
  body: string | null
  /** Photos and files: file name, type, size and whether it can be opened. Locations: name and coordinates. */
  media: { filename?: string | null; mime_type?: string | null; size?: number | null; available?: boolean; kind?: string | null; name?: string | null; latitude?: number | null; longitude?: number | null } | null
  status: WaMessageStatus
  error: string | null
  category: string | null
  fee: number
  template_id: string | null
  campaign_id: string | null
  created_at: string
  author: { id: string; name: string } | null
}

export interface WaConversationDetail extends WaConversation {
  messages: WaMessage[]
}

export interface WaConversationPage {
  items: WaConversation[]
  total: number
  /** Conversations with unread messages (all filters). */
  unread: number
}

export interface WaCampaignStats {
  recipients: number
  queued: number
  sent: number
  delivered: number
  read: number
  failed: number
  skipped: number
  fee: number
}

export interface WaAudience {
  all?: boolean
  list_ids?: string[]
  segment_ids?: string[]
  contact_ids?: string[]
}

export interface WaEstimate {
  matched: number
  eligible: number
  excluded: { no_phone: number; landline: number; opted_out: number; blocked: number; no_opt_in: number }
}

export interface WaCost {
  per_message: number
  total: number
  currency: string
  note: string
}

export interface WaReadiness {
  checks: { key: string; label: string; ok: boolean; detail: string | null }[]
  ready: boolean
  estimate: WaEstimate
  cost: WaCost
}

export type WaCampaignStatus = 'draft' | 'scheduled' | 'queued' | 'sending' | 'paused' | 'completed' | 'cancelled' | 'failed'

export interface WaCampaign {
  id: string
  name: string
  status: WaCampaignStatus
  template_id: string | null
  template: { id: string; name: string; language: string; category: WaCategory; status: WaTemplateStatus } | null
  variables: WaVariables
  audience: WaAudience
  scheduled_at: string | null
  recipient_count: number
  excluded: Partial<WaEstimate['excluded']>
  currency: string | null
  launched_at: string | null
  completed_at: string | null
  error: string | null
  created_at: string
  stats: WaCampaignStats
  /** Only on GET /campaigns/{id} while draft or scheduled. */
  readiness?: WaReadiness | null
}

export interface WaRecipient {
  id: string
  contact_id: string | null
  name: string
  phone: string | null
  status: WaMessageStatus
  error: string | null
  sent_at: string | null
  delivered_at: string | null
  read_at: string | null
  fee: number
}
