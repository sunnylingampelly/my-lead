/** Lead sources (inbound lead webhooks) API calls and query hooks. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { FacebookForm, FacebookPageChoice, LeadDelivery, LeadSource, LeadSourceKind, LeadSourcesMeta, LeadSourceUpdate, PullRun, PullSettingsUpdate } from '@/types/leadSources'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const leadSourcesApi = (appId: string) => {
  const b = `/apps/${appId}/lead-sources`
  return {
    list: () => data(http.get<LeadSource[]>(b)),
    meta: () => data(http.get<LeadSourcesMeta>(`${b}/meta`)),
    get: (id: string) => data(http.get<LeadSource>(`${b}/${id}`)),
    create: (body: { name: string; kind: LeadSourceKind }) => data(http.post<LeadSource>(b, body)),
    update: (id: string, body: LeadSourceUpdate) => data(http.patch<LeadSource>(`${b}/${id}`, body)),
    rotateUrl: (id: string) => data(http.post<LeadSource>(`${b}/${id}/rotate-url`)),
    remove: (id: string) => data(http.delete(`${b}/${id}`)),
    deliveries: (id: string) => data(http.get<LeadDelivery[]>(`${b}/${id}/deliveries`)),
    sendTest: (id: string, payload?: Record<string, unknown>) =>
      data(http.post<{ delivery: LeadDelivery }>(`${b}/${id}/test`, payload ? { payload } : {})),
    savePull: (id: string, body: PullSettingsUpdate) => data(http.put<LeadSource>(`${b}/${id}/indiamart-pull`, body)),
    pullNow: (id: string, backfill = false) => data(http.post<PullRun>(`${b}/${id}/indiamart-pull/run`, { backfill })),
    fbConnect: (id: string) => data(http.post<{ url: string }>(`${b}/${id}/facebook/connect`)),
    fbConnectTest: (id: string) => data(http.post<LeadSource>(`${b}/${id}/facebook/connect-test`)),
    fbPages: (id: string) => data(http.get<FacebookPageChoice[]>(`${b}/${id}/facebook/pages`)),
    fbChoosePage: (id: string, pageId: string) => data(http.post<LeadSource>(`${b}/${id}/facebook/page`, { page_id: pageId })),
    fbDisconnect: (id: string) => data(http.delete<LeadSource>(`${b}/${id}/facebook`)),
    fbForms: (id: string) => data(http.get<FacebookForm[]>(`${b}/${id}/facebook/forms`)),
    fbSetForms: (id: string, formIds: string[]) => data(http.put<LeadSource>(`${b}/${id}/facebook/forms`, { form_ids: formIds })),
    fbFetch: (id: string, days = 7) => data(http.post<{ added: number; error: string | null }>(`${b}/${id}/facebook/fetch`, { days })),
    fbTestLead: (id: string, platform: 'fb' | 'ig') => data(http.post<{ added: number }>(`${b}/${id}/facebook/test-lead`, { platform })),
  }
}

export const lsk = {
  all: (appId: string) => ['lead-sources', appId] as const,
  list: (appId: string) => ['lead-sources', appId, 'list'] as const,
  meta: (appId: string) => ['lead-sources', appId, 'meta'] as const,
  source: (appId: string, id: string) => ['lead-sources', appId, 'source', id] as const,
  deliveries: (appId: string, id: string) => ['lead-sources', appId, 'source', id, 'deliveries'] as const,
}

export const useLeadSources = (appId: string, enabled = true) => useQuery({ queryKey: lsk.list(appId), queryFn: () => leadSourcesApi(appId).list(), enabled })
export const useLeadSourcesMeta = (appId: string) =>
  useQuery({ queryKey: lsk.meta(appId), queryFn: () => leadSourcesApi(appId).meta(), staleTime: 60_000 })
export const useLeadSource = (appId: string, id: string) => useQuery({ queryKey: lsk.source(appId, id), queryFn: () => leadSourcesApi(appId).get(id) })
export const useLeadDeliveries = (appId: string, id: string) =>
  useQuery({ queryKey: lsk.deliveries(appId, id), queryFn: () => leadSourcesApi(appId).deliveries(id), refetchInterval: 15_000 })
