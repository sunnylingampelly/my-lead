/** Inbound AI receptionist: an AI agent answers calls to one of the business's own numbers and can book meetings. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { YourNumber } from './voice'

export interface Receptionist {
  id: string
  name: string
  number: string
  number_id: string | null
  status: 'active' | 'paused' | 'lapsed'
  provider: string | null
  provider_name: string | null
  /** Exotel only: the address to paste into a Voicebot applet in the number's call flow. */
  setup_url: string | null
  agent: { id: string; name: string } | null
  booking_page: { id: string; name: string } | null
  campaign_id: string | null
  has_calls: boolean
  created_at: string
}

export interface ReceptionistMeta {
  live: boolean
  /** The workspace's numbers; `available` is false when another receptionist already answers it. */
  numbers: (YourNumber & { available: boolean })[]
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const receptionistApi = (appId: string) => {
  const b = `/apps/${appId}/voice/receptionists`
  return {
    list: () => data(http.get<{ meta: ReceptionistMeta; items: Receptionist[] }>(b)),
    create: (body: { name?: string; agent_id: string; booking_page_id?: string | null; number_id: string }) =>
      data(http.post<Receptionist & { setup_note: string | null }>(b, body)),
    update: (id: string, body: { name?: string; agent_id?: string; booking_page_id?: string | null; status?: 'active' | 'paused' }) =>
      data(http.patch<Receptionist>(`${b}/${id}`, body)),
    release: (id: string) => data(http.delete(`${b}/${id}`)),
  }
}

export const receptionistKey = (appId: string) => ['voice', appId, 'receptionists'] as const
export const useReceptionists = (appId: string) => useQuery({ queryKey: receptionistKey(appId), queryFn: () => receptionistApi(appId).list() })
