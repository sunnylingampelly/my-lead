/** Google Calendar sync for booking page hosts: the signed-in user's own connection. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export interface CalendarStatus {
  /** False when Google Calendar isn't set up on this server: the feature is hidden. */
  configured: boolean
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
  connect: () => data(http.post<{ url: string }>('/users/me/calendar/google/connect')),
  calendars: () => data(http.get<CalendarChoice[]>('/users/me/calendar/calendars')),
  update: (body: { calendar_id?: string; check_conflicts?: boolean }) => data(http.patch<CalendarStatus>('/users/me/calendar', body)),
  disconnect: () => data(http.delete('/users/me/calendar')),
}

export const calendarKeys = {
  status: ['me', 'calendar'] as const,
  calendars: ['me', 'calendar', 'calendars'] as const,
}

export const useCalendarStatus = () => useQuery({ queryKey: calendarKeys.status, queryFn: calendarApi.status })
export const useCalendarChoices = (enabled: boolean) =>
  useQuery({ queryKey: calendarKeys.calendars, queryFn: calendarApi.calendars, enabled, staleTime: 60_000 })
