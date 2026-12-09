/** Integrations of an application: Google Sheets sync (connection and feeds). */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export interface SheetFeed {
  id: string
  name: string
  event: string
  event_label: string
  form_id: string | null
  spreadsheet_url: string
  columns: string[]
  enabled: boolean
  rows_sent: number
  last_row_at: string | null
  last_error: string | null
  created_at: string
}

export interface SheetsStatus {
  /** False when Google isn't set up on this server: Google Sheets is hidden. */
  configured: boolean
  status: 'not_connected' | 'connected' | 'revoked'
  connected: boolean
  account_email: string | null
  connected_by: string | null
  last_error: string | null
  events: { key: string; label: string }[]
  feeds: SheetFeed[]
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const sheetsApi = (appId: string) => {
  const b = `/apps/${appId}/integrations/google-sheets`
  return {
    status: () => data(http.get<SheetsStatus>(b)),
    connect: () => data(http.post<{ url: string }>(`${b}/connect`)),
    disconnect: () => data(http.delete(b)),
    createFeed: (body: { name?: string; event: string; form_id?: string | null }) => data(http.post<SheetFeed>(`${b}/feeds`, body)),
    updateFeed: (id: string, body: { name?: string; enabled?: boolean }) => data(http.patch<SheetFeed>(`${b}/feeds/${id}`, body)),
    deleteFeed: (id: string) => data(http.delete(`${b}/feeds/${id}`)),
  }
}

export const sheetsKey = (appId: string) => ['apps', appId, 'integrations', 'sheets'] as const
export const useSheets = (appId: string) => useQuery({ queryKey: sheetsKey(appId), queryFn: () => sheetsApi(appId).status() })
