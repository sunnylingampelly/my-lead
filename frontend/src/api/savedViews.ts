import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export type SavedViewPage = 'leads' | 'deals'

export interface SavedView {
  id: string
  page: SavedViewPage
  name: string
  /** The list's filters as a query string, e.g. "owner=me&stage=..." */
  query: string
  shared: boolean
  mine: boolean
  /** Who made it, for a teammate's shared view. */
  owner: string | null
  can_delete: boolean
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const savedViewsApi = (appId: string) => {
  const b = `/apps/${appId}/views`
  return {
    list: (page: SavedViewPage) => data(http.get<SavedView[]>(b, { params: { page } })),
    create: (body: { page: SavedViewPage; name: string; query: string; shared: boolean }) => data(http.post<SavedView>(b, body)),
    update: (id: string, body: { name?: string; query?: string; shared?: boolean }) => data(http.patch<SavedView>(`${b}/${id}`, body)),
    remove: (id: string) => http.delete(`${b}/${id}`),
  }
}

export const savedViewKeys = { list: (appId: string, page: SavedViewPage) => ['saved-views', appId, page] as const }

export function useSavedViews(appId: string, page: SavedViewPage) {
  return useQuery({ queryKey: savedViewKeys.list(appId, page), queryFn: () => savedViewsApi(appId).list(page) })
}
