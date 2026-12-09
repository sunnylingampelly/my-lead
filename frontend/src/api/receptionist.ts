/** Inbound AI receptionist: dedicated US numbers answered by an AI agent that can book meetings. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export interface Receptionist {
  id: string
  name: string
  number: string
  status: 'active' | 'paused' | 'lapsed'
  agent: { id: string; name: string } | null
  booking_page: { id: string; name: string } | null
  campaign_id: string | null
  has_calls: boolean
  included: boolean
  monthly_price: number
  currency: string | null
  paid_until: string | null
  renewal_failed_at: string | null
  created_at: string
}

export interface ReceptionistMeta {
  country: string
  monthly_price_usd: number
  /** The Pro plan's included number is still free to take. */
  included_available: boolean
  live: boolean
  numbers_available: boolean
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const receptionistApi = (appId: string) => {
  const b = `/apps/${appId}/voice/receptionists`
  return {
    list: () => data(http.get<{ meta: ReceptionistMeta; items: Receptionist[] }>(b)),
    create: (body: { name?: string; agent_id: string; booking_page_id?: string | null }) => data(http.post<Receptionist>(b, body)),
    update: (id: string, body: { name?: string; agent_id?: string; booking_page_id?: string | null; status?: 'active' | 'paused' }) =>
      data(http.patch<Receptionist>(`${b}/${id}`, body)),
    release: (id: string) => data(http.delete(`${b}/${id}`)),
  }
}

export const receptionistKey = (appId: string) => ['voice', appId, 'receptionists'] as const
export const useReceptionists = (appId: string) => useQuery({ queryKey: receptionistKey(appId), queryFn: () => receptionistApi(appId).list() })
