/** Calendar sync (Google or Outlook) and Zoom for booking page hosts: the signed-in user's own connections. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export type CalendarProvider = 'google' | 'microsoft'

export interface ZoomStatus {
  configured: boolean
  status: 'not_connected' | 'connected' | 'revoked'
  connected: boolean
  account_email: string | null
}

export interface CalendarStatus {
  /** False when no calendar provider is set up on this server. */
  configured: boolean
  providers: Record<CalendarProvider, boolean>
  provider: CalendarProvider | null
  zoom: ZoomStatus
  status: 'not_connected' | 'connected' | 'revoked'
  connected: boolean
  account_email: string | null
  calendar_id: string | null
  calendar_name: string | null
  check_conflicts: boolean
  can_list_calendars: boolean
  last_error: string | null
  connected_at: string | null
}

export interface CalendarChoice {
  id: string
  name: string
  primary: boolean
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const calendarApi = {
  status: () => data(http.get<CalendarStatus>('/users/me/calendar')),
  connect: (provider: CalendarProvider | 'zoom' = 'google') => data(http.post<{ url: string }>(`/users/me/calendar/${provider}/connect`)),
  calendars: () => data(http.get<CalendarChoice[]>('/users/me/calendar/calendars')),
  update: (body: { calendar_id?: string; check_conflicts?: boolean }) => data(http.patch<CalendarStatus>('/users/me/calendar', body)),
  disconnect: () => data(http.delete('/users/me/calendar')),
  disconnectZoom: () => data(http.delete('/users/me/calendar/zoom')),
}

export const calendarKeys = {
  status: ['me', 'calendar'] as const,
  calendars: ['me', 'calendar', 'calendars'] as const,
}

export const useCalendarStatus = () => useQuery({ queryKey: calendarKeys.status, queryFn: calendarApi.status })
export const useCalendarChoices = (enabled: boolean) =>
  useQuery({ queryKey: calendarKeys.calendars, queryFn: calendarApi.calendars, enabled, staleTime: 60_000 })
