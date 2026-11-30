/** Prospecting API: searches (ideal-customer profiles), companies found, decision makers, verification,
 * do-not-contact and adding prospects to the CRM. */
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type ProspectCountry = 'IN' | 'AE' | 'US'
export type EmailStatus = 'none' | 'guess' | 'verified' | 'risky' | 'invalid' | 'unknown'

export interface ProspectCriteria {
  keywords: string[]
  locations: { city: string | null; country: ProspectCountry }[]
  size?: string | null
  titles: string[]
  hiring: string[]
}

export interface ProspectSearch {
  id: string
  name: string
  status: 'active' | 'paused'
  criteria: ProspectCriteria
  source: 'auto' | 'osm' | 'dataforseo'
  max_per_run: number
  schedule: 'manual' | 'daily' | 'weekly'
  auto_verify: boolean
  companies_found: number
  last_run_at: string | null
  next_run_at: string | null
  created_at: string
  last_run: {
    status: 'running' | 'done' | 'failed' | 'no_credit'
    source: string
    simulated: boolean
    found: number
    new_companies: number
    error: string | null
    started_at: string
    finished_at: string | null
  } | null
}

export interface ProspectPerson {
  id: string
  full_name: string | null
  title: string | null
  seniority: 'owner' | 'exec' | 'manager' | 'other' | 'inbox'
  email: string | null
  email_source: 'published' | 'pattern' | null
  email_status: EmailStatus
  verifier: string | null
  verified_at: string | null
  source_url: string | null
  status: 'new' | 'excluded' | 'promoted'
  contact_id: string | null
}

export interface ProspectSignal {
  id: string
  code: string
  label: string
  value: string | null
  confidence: number
  evidence_url: string | null
}

export interface ProspectCompany {
  id: string
  name: string
  domain: string
  website: string | null
  phone: string | null
  address: string | null
  city: string | null
  country: string | null
  category: string | null
  rating: number | null
  reviews: number | null
  source: string
  matched_keyword: string | null
  description: string | null
  tech: string[]
  research_status: 'queued' | 'done' | 'unreachable' | 'challenged' | 'failed'
  research_error: string | null
  researched_at: string | null
  status: 'new' | 'excluded' | 'promoted'
  fit_score: number
  crm_company_id: string | null
  search_id: string | null
  created_at: string
  decision_maker: ProspectPerson | null
  email_status: EmailStatus
  people_count: number
  signal_labels?: string[]
  signals?: ProspectSignal[]
  people?: ProspectPerson[]
}

export interface ProspectsMeta {
  live: boolean
  sources: { dataforseo: boolean; osm: boolean }
  default_source: 'simulated' | 'osm' | 'dataforseo'
  verifiers: string[]
  currency: string
  prices: { company: number; verification: number }
  counts: { companies: number; researched: number; queued: number; decision_makers: number; verified_emails: number; promoted: number }
  title_presets: string[]
}

export interface CompanyFilters {
  page: number
  page_size: number
  search_id?: string
  q?: string
  status?: string
  min_score?: number
  email?: string
  signal?: string
}

export interface Exclusion {
  id: string
  kind: 'domain' | 'email'
  value: string
  reason: string | null
  created_at: string
}

export type SearchInput = {
  name: string
  criteria: ProspectCriteria
  source: ProspectSearch['source']
  max_per_run: number
  schedule: ProspectSearch['schedule']
  auto_verify: boolean
  run_now?: boolean
}

export const prospectsApi = (appId: string) => {
  const b = `/apps/${appId}/prospects`
  return {
    meta: () => data(http.get<ProspectsMeta>(`${b}/meta`)),
    searches: () => data(http.get<ProspectSearch[]>(`${b}/searches`)),
    createSearch: (body: SearchInput) => data(http.post<ProspectSearch>(`${b}/searches`, body)),
    updateSearch: (id: string, body: Partial<SearchInput> & { status?: 'active' | 'paused' }) => data(http.patch<ProspectSearch>(`${b}/searches/${id}`, body)),
    deleteSearch: (id: string) => http.delete(`${b}/searches/${id}`),
    run: (id: string) => data(http.post<{ status: string }>(`${b}/searches/${id}/run`)),
    companies: (f: CompanyFilters) => {
      const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v !== undefined && v !== '' && v !== null))
      return data(http.get<{ items: ProspectCompany[]; total: number; page: number; page_size: number }>(`${b}/companies`, { params }))
    },
    company: (id: string) => data(http.get<ProspectCompany>(`${b}/companies/${id}`)),
    research: (id: string) => data(http.post<ProspectCompany>(`${b}/companies/${id}/research`)),
    exclude: (id: string, reason?: string) => data(http.post<ProspectCompany>(`${b}/companies/${id}/exclude`, { reason })),
    promote: (id: string) => data(http.post<{ crm_company_id: string; contacts_added: number; contacts_linked: number }>(`${b}/companies/${id}/promote`)),
    verify: (personId: string) => data(http.post<ProspectPerson>(`${b}/people/${personId}/verify`)),
    exclusions: () => data(http.get<Exclusion[]>(`${b}/exclusions`)),
    addExclusion: (value: string, reason?: string) => data(http.post<Exclusion>(`${b}/exclusions`, { value, reason })),
    deleteExclusion: (id: string) => http.delete(`${b}/exclusions/${id}`),
  }
}

export const pqk = {
  all: (appId: string) => ['prospects', appId] as const,
  meta: (appId: string) => ['prospects', appId, 'meta'] as const,
  searches: (appId: string) => ['prospects', appId, 'searches'] as const,
  companies: (appId: string, f: CompanyFilters) => ['prospects', appId, 'companies', f] as const,
  company: (appId: string, id: string) => ['prospects', appId, 'company', id] as const,
  exclusions: (appId: string) => ['prospects', appId, 'exclusions'] as const,
}

/** True while a search is running, or was just created and its first run hasn't reported yet. */
export function searchPending(s: ProspectSearch) {
  return s.last_run?.status === 'running' || (!s.last_run && s.status === 'active' && Date.now() - new Date(s.created_at).getTime() < 120_000)
}

/** Searches; refreshes every few seconds while one is running. */
export function useProspectSearches(appId: string) {
  return useQuery({
    queryKey: pqk.searches(appId),
    queryFn: () => prospectsApi(appId).searches(),
    refetchInterval: (q) => (q.state.data?.some(searchPending) ? 3000 : false),
  })
}

/** Counts and prices; polls while searches run or companies wait for research. */
export function useProspectsMeta(appId: string, pending = false) {
  return useQuery({
    queryKey: pqk.meta(appId),
    queryFn: () => prospectsApi(appId).meta(),
    refetchInterval: (q) => (pending || (q.state.data?.counts.queued ?? 0) > 0 ? 4000 : false),
  })
}

export function useProspectCompanies(appId: string, f: CompanyFilters, busy = false) {
  return useQuery({
    queryKey: pqk.companies(appId, f),
    queryFn: () => prospectsApi(appId).companies(f),
    placeholderData: keepPreviousData,
    refetchInterval: busy ? 4000 : false,
  })
}

export function useProspectCompany(appId: string, id: string | null) {
  return useQuery({ queryKey: pqk.company(appId, id ?? ''), queryFn: () => prospectsApi(appId).company(id!), enabled: !!id })
}

export function useExclusions(appId: string) {
  return useQuery({ queryKey: pqk.exclusions(appId), queryFn: () => prospectsApi(appId).exclusions() })
}
