/** Developers settings: API keys for the public REST API and outbound event webhooks. */

export type ApiScope = 'read' | 'write'

export interface ApiKey {
  id: string
  name: string
  /** The first characters of the key, e.g. lo_live_AbCd1234. */
  key_prefix: string
  scopes: ApiScope[]
  last_used_at: string | null
  revoked_at: string | null
  created_at: string
  created_by: string | null
}

/** Returned once, when the key is created: the only time the full key is available. */
export interface ApiKeyCreated extends ApiKey {
  key: string
}

export interface WebhookEndpoint {
  id: string
  url: string
  description: string | null
  events: string[]
  enabled: boolean
  /** The signing secret. Null for people who can't manage webhooks. */
  secret: string | null
  failure_count: number
  disabled_reason: string | null
  last_success_at: string | null
  last_failure_at: string | null
  created_at: string
  updated_at: string
}

export interface WebhookEndpointInput {
  url?: string
  events?: string[]
  description?: string | null
  enabled?: boolean
}

export interface WebhookDelivery {
  id: string
  event_id: string
  event_type: string
  status: 'pending' | 'retrying' | 'succeeded' | 'failed'
  attempts: number
  next_attempt_at: string | null
  last_attempt_at: string | null
  response_status: number | null
  response_body: string | null
  error: string | null
  duration_ms: number | null
  is_test: boolean
  payload: unknown
  created_at: string
}

export interface DevelopersMeta {
  /** False on Starter: the page shows an upgrade prompt and creating keys or endpoints asks to upgrade. */
  api_access: boolean
  base_url: string
  scopes: ApiScope[]
  events: { key: string; label: string }[]
  signature_header: string
  can_manage: boolean
}
