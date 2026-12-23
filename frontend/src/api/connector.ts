/** The Claude connector: the OAuth consent page and an application's connected apps. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export interface ConnectorWorkspace {
  id: string
  name: string
  organization: { id: string; name: string }
  role: string
  /** This person can make changes here, so "Allow changes" can be offered. */
  can_write: boolean
  /** An admin turned AI connectors off for this workspace, so it can't be connected. */
  connectors_enabled: boolean
}

export interface AuthorizeInfo {
  client: { name: string; redirect_host: string | null }
  workspaces: ConnectorWorkspace[]
}

export interface AuthorizeBody {
  client_id: string
  redirect_uri: string
  approve: boolean
  application_id?: string
  allow_write?: boolean
  code_challenge?: string | null
  code_challenge_method?: string | null
  state?: string | null
  resource?: string | null
}

export interface ConnectorConnection {
  id: string
  client_name: string
  scopes: string[]
  user: { id: string; name: string; email: string } | null
  created_at: string
  last_used_at: string | null
}

export interface ConnectorInfo {
  mcp_url: string
  /** AI connectors are allowed in this workspace. */
  enabled: boolean
  /** This person may turn them on or off. */
  can_manage: boolean
  connections: ConnectorConnection[]
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const connectorApi = {
  authorizeInfo: (client_id: string, redirect_uri: string) =>
    data(http.get<AuthorizeInfo>('/oauth/authorize-info', { params: { client_id, redirect_uri } })),
  authorize: (body: AuthorizeBody) => data(http.post<{ redirect_to: string }>('/oauth/authorize', body)),
  info: (appId: string) => data(http.get<ConnectorInfo>(`/apps/${appId}/connector`)),
  disconnect: (appId: string, id: string) => data(http.delete(`/apps/${appId}/connector/connections/${id}`)),
  setEnabled: (appId: string, enabled: boolean) =>
    data(http.put<{ enabled: boolean }>(`/apps/${appId}/connector/settings`, { enabled })),
}

export const connectorKey = (appId: string) => ['connector', appId] as const

export const useConnector = (appId: string) => useQuery({ queryKey: connectorKey(appId), queryFn: () => connectorApi.info(appId) })
