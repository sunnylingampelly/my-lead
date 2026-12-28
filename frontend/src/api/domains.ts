import { useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export interface DomainContact {
  first_name: string
  last_name: string
  organization: string | null
  email: string
  phone: string
  address1: string
  address2: string | null
  city: string
  state: string
  postal_code: string
  country: string
}

export interface DomainsStatus {
  available: boolean
  simulated: boolean
  currency: string
  wallet_available: number
  contact: DomainContact | null
  renew_days_before: number
  reactivate_days: number
  /** Why buying is off; only sent to platform admins. */
  setup_hint?: string | null
}

export interface DomainOffer {
  domain: string
  tld: string
  available: boolean
  premium: boolean
  popular: boolean
  privacy: boolean
  min_years: number
  total?: number
  renew_price?: number
  /** Total for each term (years as keys), from the minimum to 5. */
  prices?: Record<string, number>
  currency?: string
  years?: number
}

export interface DomainSearch {
  query: string
  exact: DomainOffer
  suggestions: DomainOffer[]
  taken: string[]
}

export interface Domain {
  id: string
  name: string
  tld: string
  status: 'pending' | 'active' | 'expired'
  phase: 'pending' | 'active' | 'expiring' | 'expired' | 'lost'
  provider: string
  registered_at: string | null
  expires_at: string | null
  days_left: number | null
  auto_renew: boolean
  privacy: boolean
  locked: boolean
  premium: boolean
  renew_price: number | null
  currency: string | null
  custom_nameservers: string[]
  renewal_problem: string | null
  auto_renew_on: string | null
}

export interface DnsRecord {
  id: string
  name: string
  type: string
  value: string
  priority: number
  ttl: number
}

export type DnsRecordIn = { name: string; type: string; value: string; priority?: number | null; ttl?: number | null }

export const domainsApi = (appId: string) => {
  const b = `/apps/${appId}/domains`
  return {
    status: () => data(http.get<DomainsStatus>(`${b}/status`)),
    search: (q: string) => data(http.get<DomainSearch>(`${b}/search`, { params: { q } })),
    list: () => data(http.get<{ items: Domain[] }>(b)),
    get: (id: string) => data(http.get<Domain>(`${b}/${id}`)),
    buy: (body: { domain: string; years: number; auto_renew: boolean; contact?: DomainContact | null }) =>
      data(http.post<Domain>(b, body)),
    saveContact: (body: DomainContact) => data(http.put<DomainContact>(`${b}/contact`, body)),
    update: (id: string, body: { auto_renew?: boolean; locked?: boolean }) => data(http.patch<Domain>(`${b}/${id}`, body)),
    renew: (id: string, years: number) => data(http.post<Domain>(`${b}/${id}/renew`, { years })),
    nameservers: (id: string, nameservers: string[]) => data(http.put<Domain>(`${b}/${id}/nameservers`, { nameservers })),
    dns: (id: string) => data(http.get<{ custom_nameservers: string[]; records: DnsRecord[] }>(`${b}/${id}/dns`)),
    addRecord: (id: string, body: DnsRecordIn) => data(http.post<{ records: DnsRecord[] }>(`${b}/${id}/dns`, body)),
    updateRecord: (id: string, rid: string, body: DnsRecordIn) =>
      data(http.put<{ records: DnsRecord[] }>(`${b}/${id}/dns/${rid}`, body)),
    deleteRecord: (id: string, rid: string) => data(http.delete<{ records: DnsRecord[] }>(`${b}/${id}/dns/${rid}`)),
    preset: (id: string, preset: 'email' | 'redirect' | 'website', value?: string) =>
      data(http.post<{ records: DnsRecord[]; done: string[] }>(`${b}/${id}/dns/preset`, { preset, value })),
  }
}

export const dqk = {
  all: (appId: string) => ['domains', appId] as const,
  status: (appId: string) => ['domains', appId, 'status'] as const,
  list: (appId: string) => ['domains', appId, 'list'] as const,
  one: (appId: string, id: string) => ['domains', appId, 'one', id] as const,
  dns: (appId: string, id: string) => ['domains', appId, 'dns', id] as const,
  search: (appId: string, q: string) => ['domains', appId, 'search', q] as const,
}

export const useDomainsStatus = (appId: string) =>
  useQuery({ queryKey: dqk.status(appId), queryFn: () => domainsApi(appId).status() })
export const useDomains = (appId: string) => useQuery({ queryKey: dqk.list(appId), queryFn: () => domainsApi(appId).list() })
export const useDomain = (appId: string, id: string) =>
  useQuery({ queryKey: dqk.one(appId, id), queryFn: () => domainsApi(appId).get(id) })
export const useDomainDns = (appId: string, id: string, enabled = true) =>
  useQuery({ queryKey: dqk.dns(appId, id), queryFn: () => domainsApi(appId).dns(id), enabled })
export const useDomainSearch = (appId: string, q: string) =>
  useQuery({ queryKey: dqk.search(appId, q), queryFn: () => domainsApi(appId).search(q), enabled: q.length > 0, staleTime: 60_000, retry: false })

/** ₹1,199 / $14.99 */
export function money(amount: number | null | undefined, currency: string | null | undefined): string {
  if (amount == null) return ''
  const cur = currency || 'INR'
  return new Intl.NumberFormat(cur === 'INR' ? 'en-IN' : 'en-US', {
    style: 'currency',
    currency: cur,
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(amount)
}
