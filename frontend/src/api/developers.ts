/** Developers settings (API keys, webhook endpoints, delivery log) API calls and query hooks. */
import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { ApiKey, ApiKeyCreated, ApiScope, DevelopersMeta, WebhookDelivery, WebhookEndpoint, WebhookEndpointInput } from '@/types/developers'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const developersApi = (appId: string) => {
  const b = `/apps/${appId}/developers`
  return {
    meta: () => data(http.get<DevelopersMeta>(`${b}/meta`)),
    keys: () => data(http.get<ApiKey[]>(`${b}/keys`)),
    createKey: (body: { name: string; scopes: ApiScope[] }) => data(http.post<ApiKeyCreated>(`${b}/keys`, body)),
    renameKey: (id: string, name: string) => data(http.patch<ApiKey>(`${b}/keys/${id}`, { name })),
    revokeKey: (id: string) => data(http.post<ApiKey>(`${b}/keys/${id}/revoke`)),
    endpoints: () => data(http.get<WebhookEndpoint[]>(`${b}/webhooks`)),
    createEndpoint: (body: WebhookEndpointInput & { url: string; events: string[] }) => data(http.post<WebhookEndpoint>(`${b}/webhooks`, body)),
    updateEndpoint: (id: string, body: WebhookEndpointInput) => data(http.patch<WebhookEndpoint>(`${b}/webhooks/${id}`, body)),
    rotateSecret: (id: string) => data(http.post<WebhookEndpoint>(`${b}/webhooks/${id}/rotate-secret`)),
    removeEndpoint: (id: string) => data(http.delete(`${b}/webhooks/${id}`)),
    deliveries: (id: string) => data(http.get<WebhookDelivery[]>(`${b}/webhooks/${id}/deliveries`)),
    sendTest: (id: string, event?: string) => data(http.post<WebhookDelivery>(`${b}/webhooks/${id}/test`, event ? { event } : {})),
  }
}

export const dvk = {
  all: (appId: string) => ['developers', appId] as const,
  meta: (appId: string) => ['developers', appId, 'meta'] as const,
  keys: (appId: string) => ['developers', appId, 'keys'] as const,
  endpoints: (appId: string) => ['developers', appId, 'webhooks'] as const,
  deliveries: (appId: string, id: string) => ['developers', appId, 'webhooks', id, 'deliveries'] as const,
}

export const useDevelopersMeta = (appId: string) =>
  useQuery({
    queryKey: dvk.meta(appId),
    queryFn: () => developersApi(appId).meta(),
  })
export const useApiKeys = (appId: string) =>
  useQuery({
    queryKey: dvk.keys(appId),
    queryFn: () => developersApi(appId).keys(),
  })
export const useWebhookEndpoints = (appId: string) =>
  useQuery({
    queryKey: dvk.endpoints(appId),
    queryFn: () => developersApi(appId).endpoints(),
  })
export const useWebhookDeliveries = (appId: string, id: string, enabled = true) =>
  useQuery({
    queryKey: dvk.deliveries(appId, id),
    queryFn: () => developersApi(appId).deliveries(id),
    enabled,
    refetchInterval: 15_000,
  })
