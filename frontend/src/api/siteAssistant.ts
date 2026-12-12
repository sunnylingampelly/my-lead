import { http } from './client'

/** Lead Orbit's own website assistant (Platform admin > Website assistant). */
export interface SiteAssistant {
  organization_id: string
  application_id: string
  bot_id: string
  status: 'draft' | 'live'
  public_key: string
  allowed_domains: string[]
  ai_configured: boolean
  last_30_days: { conversations: number; leads: number; ai_cost_usd: number }
  unanswered: number
  builtin_knowledge: { title: string; chars: number; synced_at: string | null }[]
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const siteAssistantApi = {
  /** Sets up the internal workspace and assistant on first use and refreshes the built-in knowledge. */
  get: () => data(http.get<SiteAssistant>('/admin/site-assistant')),
  sync: () => data(http.post<SiteAssistant & { sync: { added: number; updated: number; removed: number } }>('/admin/site-assistant/sync')),
}
