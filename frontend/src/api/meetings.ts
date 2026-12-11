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
  /** Their answer to recording: granted | declined. */
  consent: 'granted' | 'declined' | null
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
  recording: 'off' | 'pending' | 'on' | 'declined'
  recorded: boolean
  recording_deleted_at: string | null
  notes_status: 'none' | 'queued' | 'processing' | 'ready' | 'failed' | 'no_credit'
  summary: string | null
  notes: MeetingNotes | null
  notes_charge: { amount: number; currency: string } | null
  notes_error: string | null
  /** Clinics: the AI notes are a draft for the doctor to review. */
  notes_draft: boolean
  transcript: { speaker: string; role: string; start_ms: number; text: string }[]
  participants: MeetingParticipant[]
  created_at: string
  /** On the meeting page only: the deal it's about (the one the notes looked at, else the guest's open deal). */
  deal?: MeetingDeal | null
}

export interface MeetingDeal {
  id: string
  title: string
  status: 'open' | 'won' | 'lost'
  stage: string | null
  amount: number
  currency: string
  expected_close_date: string | null
}

/** CRM updates the AI notes suggest; the team applies each one. */
export interface MeetingCrmSuggestions {
  deal_id: string | null
  pipeline_id: string
  currency: string
  reason: string
  suggestions: { field: 'stage' | 'amount' | 'expected_close_date'; value: string; label: string; status: 'pending' | 'applied' }[]
}

export interface MeetingNotes {
  key_points: string[]
  action_items: { title: string; owner: 'host' | 'guest'; due_in_days: number; task_id: string | null }[]
  follow_up_email: { subject: string; body: string }
  next_step: string
  sentiment: 'positive' | 'neutral' | 'negative'
  simulated?: boolean
  minutes?: number
  crm?: MeetingCrmSuggestions | null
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
  /** A line shown to guests, e.g. a doctor's registration number. */
  registration: string | null
}

export interface MeetSettings {
  /** The host may record (audio, with everyone's consent) for AI notes. */
  recording: boolean
  /** US clinics: recording and AI notes are always off (no HIPAA agreement). */
  recording_locked: boolean
  /** Starter: recording and AI notes are part of Pro. */
  recording_needs_pro: boolean
  clinic: boolean
  /** Clinics: AI notes are labelled a draft for the doctor to review. */
  draft_notes: boolean
  registration: string | null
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
    makeNotes: (id: string) => data(http.post<Meeting>(`${b}/${id}/notes`)),
    actionTask: (id: string, index: number) => data(http.post<{ task_id: string }>(`${b}/${id}/action-items/${index}/task`)),
    applyCrmUpdate: (id: string, index: number) => data(http.post<Meeting>(`${b}/${id}/crm-updates/${index}/apply`)),
    createDeal: (id: string) => data(http.post<Meeting>(`${b}/${id}/deal`)),
    relayStats: () => data(http.get<RelayStats>(`${b}/relay-stats`)),
    settings: () => data(http.get<MeetSettings>(`${b}/settings`)),
    updateSettings: (body: { recording?: boolean; registration?: string }) => data(http.patch<MeetSettings>(`${b}/settings`, body)),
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
  settings: (appId: string) => ['meetings', appId, 'settings'] as const,
}

export const useMeetings = (appId: string, when: 'upcoming' | 'past') =>
  useQuery({ queryKey: meetingKeys.list(appId, when), queryFn: () => meetingsApi(appId).list(when), refetchInterval: 30_000 })
