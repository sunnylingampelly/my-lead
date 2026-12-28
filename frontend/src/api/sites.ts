import { useQuery } from '@tanstack/react-query'
import type { Data } from '@puckeditor/core'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export interface SiteTheme {
  primary?: string
  font?: string
  heading_font?: string
  radius?: 'sharp' | 'soft' | 'round'
}

export interface SiteSettings {
  logo_text?: string
  logo_url?: string
  logo_text_with_image?: boolean
  nav_cta_label?: string
  nav_cta_link?: string
  footer_text?: string
  phone?: string
  email?: string
  address?: string
  description?: string
  share_image?: string
  favicon_url?: string
  chat_bot_id?: string
  socials?: Partial<Record<'instagram' | 'facebook' | 'linkedin' | 'x' | 'youtube', string>>
}

export interface SitePage {
  id: string
  title: string
  slug: string
  position: number
  show_in_nav: boolean
  seo_title: string | null
  seo_description: string | null
  is_home: boolean
  published: boolean
  changed: boolean
  data?: Data
}

export interface DomainRecord {
  type: string
  host: string
  value: string
}

export interface Site {
  id: string
  name: string
  subdomain: string
  status: 'draft' | 'published'
  template: string
  address: string
  url: string
  preview_url: string | null
  theme: SiteTheme
  settings: SiteSettings
  custom_domain: string | null
  domain_id: string | null
  domain_status: 'pending' | 'active' | 'failed' | null
  domain_live: boolean
  published_at: string | null
  updated_at: string | null
  pages?: SitePage[]
  has_changes?: boolean
  domain_records?: DomainRecord[]
  base_domain?: string
}

export interface SiteTemplate {
  key: string
  label: string
  description: string
  primary: string
}

export interface SiteEmbeds {
  forms: { id: string; name: string; published: boolean }[]
  booking_pages: { id: string; name: string }[]
  chatbots: { id: string; name: string; live: boolean }[]
  embed_base: string
}

export const sitesApi = (appId: string) => {
  const b = `/apps/${appId}/sites`
  return {
    templates: () => data(http.get<{ items: SiteTemplate[]; base_domain: string }>(`${b}/templates`)),
    embeds: () => data(http.get<SiteEmbeds>(`${b}/embeds`)),
    suggest: (name: string) => data(http.get<{ subdomain: string }>(`${b}/subdomain`, { params: { name } })),
    checkSubdomain: (check: string) =>
      data(http.get<{ subdomain: string; valid: boolean; available: boolean }>(`${b}/subdomain`, { params: { check } })),
    list: () => data(http.get<{ items: Site[]; base_domain: string }>(b)),
    get: (id: string) => data(http.get<Site>(`${b}/${id}`)),
    create: (body: { name: string; template: string; subdomain?: string }) => data(http.post<Site>(b, body)),
    update: (id: string, body: { name?: string; subdomain?: string; theme?: SiteTheme; settings?: SiteSettings }) =>
      data(http.patch<Site>(`${b}/${id}`, body)),
    remove: (id: string) => http.delete(`${b}/${id}`),
    publish: (id: string) => data(http.post<Site>(`${b}/${id}/publish`)),
    unpublish: (id: string) => data(http.post<Site>(`${b}/${id}/unpublish`)),
    page: (id: string, pageId: string) => data(http.get<SitePage>(`${b}/${id}/pages/${pageId}`)),
    addPage: (id: string, body: { title: string; slug?: string }) => data(http.post<SitePage>(`${b}/${id}/pages`, body)),
    updatePage: (
      id: string,
      pageId: string,
      body: Partial<Pick<SitePage, 'title' | 'slug' | 'seo_title' | 'seo_description' | 'show_in_nav'>> & { data?: Data },
    ) => data(http.patch<SitePage>(`${b}/${id}/pages/${pageId}`, body)),
    reorder: (id: string, page_ids: string[]) => data(http.put<{ items: SitePage[] }>(`${b}/${id}/pages/order`, { page_ids })),
    deletePage: (id: string, pageId: string) => http.delete(`${b}/${id}/pages/${pageId}`),
    connectDomain: (id: string, body: { domain?: string; domain_id?: string }) => data(http.put<Site>(`${b}/${id}/domain`, body)),
    checkDomain: (id: string) => data(http.post<Site>(`${b}/${id}/domain/check`)),
    disconnectDomain: (id: string) => data(http.delete<Site>(`${b}/${id}/domain`)),
  }
}

export const sqk = {
  all: (appId: string) => ['sites', appId] as const,
  list: (appId: string) => ['sites', appId, 'list'] as const,
  one: (appId: string, id: string) => ['sites', appId, 'one', id] as const,
  page: (appId: string, id: string, pageId: string) => ['sites', appId, 'page', id, pageId] as const,
  templates: (appId: string) => ['sites', appId, 'templates'] as const,
  embeds: (appId: string) => ['sites', appId, 'embeds'] as const,
}

export const useSites = (appId: string) => useQuery({ queryKey: sqk.list(appId), queryFn: () => sitesApi(appId).list() })
export const useSite = (appId: string, id: string) =>
  useQuery({ queryKey: sqk.one(appId, id), queryFn: () => sitesApi(appId).get(id) })
export const useSitePage = (appId: string, id: string, pageId: string | undefined) =>
  useQuery({
    queryKey: sqk.page(appId, id, pageId || ''),
    queryFn: () => sitesApi(appId).page(id, pageId!),
    enabled: !!pageId,
    staleTime: Infinity,
    gcTime: 0,
  })
export const useSiteTemplates = (appId: string) =>
  useQuery({ queryKey: sqk.templates(appId), queryFn: () => sitesApi(appId).templates(), staleTime: Infinity })
export const useSiteEmbeds = (appId: string) =>
  useQuery({ queryKey: sqk.embeds(appId), queryFn: () => sitesApi(appId).embeds(), staleTime: 60_000 })

/** The stylesheet published sites use; the editor's canvas loads the same file. */
export const SITE_CSS = '/api/v1/public/sites/assets/site.css'
