/** Prospecting API: searches (ideal-customer profiles), companies found from free open data, decision makers,
 * the source of every value, free email checks, exports, erasure, do-not-contact and adding prospects to the CRM. */
import type { EnrollmentStatus } from './outreach'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type ProspectCountry = 'IN' | 'AE' | 'US'
/** Free checks: valid_domain | role | pattern_guess | no_mx | invalid_syntax | disposable | unchecked. Older rows may
 * still say guess | verified | risky | invalid | unknown (from the removed paid verifiers). */
export type EmailStatus =
  | 'none'
  | 'valid_domain'
  | 'role'
  | 'pattern_guess'
  | 'no_mx'
  | 'invalid_syntax'
  | 'disposable'
  | 'unchecked'
  | 'guess'
  | 'verified'
  | 'risky'
  | 'invalid'
  | 'unknown'
export type ProspectSource = 'auto' | 'osm' | 'wikidata' | 'overture'
export type CompanySize = '1-10' | '11-50' | '51-200' | '201-1000' | '1000+'
export type ResearchStatus = 'queued' | 'crawling' | 'done' | 'blocked' | 'no_website' | 'unreachable' | 'challenged' | 'failed'

export interface ProspectCriteria {
  keywords: string[]
  locations: { city: string | null; country: ProspectCountry }[]
  size?: CompanySize | null
  titles: string[]
  hiring: string[]
}

export interface ProspectSearch {
  id: string
  name: string
  status: 'active' | 'paused'
  criteria: ProspectCriteria
  source: ProspectSource | 'dataforseo'
  max_per_run: number
  schedule: 'manual' | 'daily' | 'weekly'
  auto_verify: boolean
  companies_found: number
  last_run_at: string | null
  next_run_at: string | null
  created_at: string
  last_run: {
    status: 'running' | 'done' | 'failed' | 'no_credit' | 'plan_limit'
    source: string
    simulated: boolean
    found: number
    new_companies: number
    error: string | null
    stats?: { sources: Record<string, number>; merged: number; notes: string[] } | null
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
  email_source_url: string | null
  email_status: EmailStatus
  email_checks: { mx: boolean | null; a_fallback: boolean | null; role: boolean; free_mail: boolean; disposable: boolean; checked_at: string | null } | null
  verifier: string | null
  verified_at: string | null
  source_url: string | null
  method: string | null
  linkedin_url: string | null
  found_at: string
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

/** Where a value came from: the source (osm, wikidata, overture, website, website_guess...), its URL, how and when. */
export interface FieldSource {
  source: string
  url: string | null
  method: string | null
  at: string | null
}

export interface ProspectFact {
  id: string
  kind: 'email' | 'phone' | 'social' | 'job' | 'careers' | 'website' | 'logo'
  value: string
  label: string | null
  status: string | null
  detail: Record<string, unknown> | null
  source: string
  source_url: string | null
  method: string | null
  found_at: string
}

export interface ScoreFactor {
  code: string
  label: string
  points: number
  max: number
  detail: string
}

export interface ProspectCompany {
  id: string
  name: string
  domain: string | null
  website: string | null
  phone: string | null
  phone_valid: boolean | null
  phone_type: string | null
  industry: string | null
  employees: number | null
  logo_url: string | null
  address: string | null
  city: string | null
  country: string | null
  category: string | null
  rating: number | null
  reviews: number | null
  source: string
  sources: { source: string; ref: string | null; url: string | null; at: string | null }[]
  field_sources: Record<string, FieldSource>
  matched_keyword: string | null
  description: string | null
  tech: string[]
  research_status: ResearchStatus
  research_error: string | null
  researched_at: string | null
  crawl_pages: number
  status: 'new' | 'excluded' | 'promoted'
  fit_score: number
  score_breakdown: ScoreFactor[]
  attribution: string[]
  crm_company_id: string | null
  search_id: string | null
  created_at: string
  decision_maker: ProspectPerson | null
  best_email: ProspectPerson | null
  email_status: EmailStatus
  people_count: number
  signal_labels?: string[]
  /** The latest cold email sequence this company is in (Outreach). */
  outreach?: { status: EnrollmentStatus; sequence: string } | null
  signals?: ProspectSignal[]
  people?: ProspectPerson[]
  facts?: ProspectFact[]
  crawl_log?: { url: string; kind: string; result: string }[]
}

export interface ProspectsMeta {
  live: boolean
  sources: { osm: boolean; wikidata: boolean; overture: boolean; geonames: boolean }
  default_source: 'simulated' | 'auto'
  email_checks: 'free'
  render_js: boolean
  currency: string
  prices: { company: number }
  attribution: string[]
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
  source: ProspectSource
  max_per_run: number
  schedule: ProspectSearch['schedule']
  auto_verify: boolean
  run_now?: boolean
}

/** The New search form, filled from a sentence (POST /understand). Nothing is searched. */
export interface UnderstoodSearch {
  keywords: string[]
  locations: { city: string; country: ProspectCountry }[]
  titles: string[]
  count: number | null
  size: CompanySize | null
  hiring: string[]
  schedule: 'daily' | 'weekly' | null
  method: 'rules' | 'ai'
  charged: { amount: number; currency: string } | null
  missing: ('keywords' | 'locations')[]
}

export const prospectsApi = (appId: string) => {
  const b = `/apps/${appId}/prospects`
  return {
    meta: () => data(http.get<ProspectsMeta>(`${b}/meta`)),
    searches: () => data(http.get<ProspectSearch[]>(`${b}/searches`)),
    understand: (text: string) => data(http.post<UnderstoodSearch>(`${b}/understand`, { text })),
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
    eraseCompany: (id: string, suppress = true) => http.post(`${b}/companies/${id}/erase`, { suppress }),
    erasePerson: (personId: string, suppress = true) => http.post(`${b}/people/${personId}/erase`, { suppress }),
    /** Path for downloadFile (CSV or Excel), with the list's current filters. */
    exportUrl: (format: 'csv' | 'xlsx', f: Partial<CompanyFilters>) => {
      const params = new URLSearchParams({ format })
      for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== '' && v !== null && k !== 'page' && k !== 'page_size') params.set(k, String(v))
      return `${b}/companies/export?${params.toString()}`
    },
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
  return useQuery({
    queryKey: pqk.company(appId, id ?? ''),
    queryFn: () => prospectsApi(appId).company(id!),
    enabled: !!id,
    // While its website is queued or being read (crawls wait on robots.txt Crawl-delay), keep it fresh.
    refetchInterval: (q) => (['queued', 'crawling'].includes(q.state.data?.research_status ?? '') ? 4000 : false),
  })
}

export function useExclusions(appId: string) {
  return useQuery({ queryKey: pqk.exclusions(appId), queryFn: () => prospectsApi(appId).exclusions() })
}
