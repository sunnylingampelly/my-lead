/** Lead Orbit Meet: rooms (one per booking on a Lead Orbit Meet page, or started by hand) and joining them. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { JoinResult } from '@/modules/meet/MeetingRoom'

export interface MeetingParticipant {
  id: string
  role: 'host' | 'guest'
  name: string
  joined_at: string | null
  left_at: string | null
  seconds: number
  connection: { type?: string; protocol?: string; network?: string; rtt_ms?: number }
}

export interface Meeting {
  id: string
  title: string
  status: 'scheduled' | 'live' | 'ended' | 'cancelled'
  url: string
  booking_id: string | null
  contact_id: string | null
  host: { id: string; name: string } | null
  guest_name: string | null
  scheduled_start: string | null
  scheduled_end: string | null
  started_at: string | null
  ended_at: string | null
  host_joined_at: string | null
  guest_joined_at: string | null
  together_seconds: number
  no_show: 'guest' | 'host' | 'none' | null
  participants: MeetingParticipant[]
  created_at: string
}

export interface PublicMeetingInfo {
  title: string
  business: string
  host_name: string | null
  guest_name: string | null
  scheduled_start: string | null
  scheduled_end: string | null
  status: string
  closed: 'cancelled' | 'over' | null
  opens_at: string | null
  booking_page_url: string | null
}

export interface RelayStats {
  days: number
  connections: number
  relayed: number
  relay_rate: number | null
  by_network: Record<string, { connections: number; relayed: number }>
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const meetingsApi = (appId: string) => {
  const b = `/apps/${appId}/meetings`
  return {
    list: (when: 'upcoming' | 'past') => data(http.get<Meeting[]>(b, { params: { when } })),
    get: (id: string) => data(http.get<Meeting>(`${b}/${id}`)),
    create: (body: { title: string; minutes: number; contact_id?: string | null }) => data(http.post<Meeting>(b, body)),
    join: (id: string, resume?: string | null) => data(http.post<JoinResult>(`${b}/${id}/join`, { resume })),
    end: (id: string) => data(http.post<Meeting>(`${b}/${id}/end`)),
    relayStats: () => data(http.get<RelayStats>(`${b}/relay-stats`)),
  }
}

export const publicMeetApi = {
  info: (token: string) => data(http.get<PublicMeetingInfo>(`/public/meet/${encodeURIComponent(token)}`)),
  join: (token: string, name: string, resume?: string | null) =>
    data(http.post<JoinResult>(`/public/meet/${encodeURIComponent(token)}/join`, { name, resume })),
}

export const meetingKeys = {
  list: (appId: string, when: string) => ['meetings', appId, when] as const,
  one: (appId: string, id: string) => ['meetings', appId, 'one', id] as const,
  relay: (appId: string) => ['meetings', appId, 'relay'] as const,
}

export const useMeetings = (appId: string, when: 'upcoming' | 'past') =>
  useQuery({ queryKey: meetingKeys.list(appId, when), queryFn: () => meetingsApi(appId).list(when), refetchInterval: 30_000 })
