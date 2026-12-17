import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export interface BlogCard {
  id: string
  slug: string
  title: string
  excerpt: string
  cover_url: string | null
  cover_alt: string
  category: string | null
  tags: string[]
  author_name: string | null
  author_role: string | null
  featured: boolean
  published_at: string | null
  reading_minutes: number
}

export interface BlogPost extends BlogCard {
  content: string
  seo_title: string | null
  seo_description: string | null
  updated_at: string | null
  related?: BlogCard[]
}

export interface BlogAdminPost extends BlogPost {
  excerpt_raw: string | null
  status: 'draft' | 'published'
  views: number
  created_at: string | null
}

export type BlogAdminRow = BlogCard & { status: 'draft' | 'published'; views: number; updated_at: string | null }

export interface BlogList {
  items: BlogCard[]
  total: number
  page: number
  page_size: number
  pages: number
  categories: string[]
}

export type BlogPostInput = Partial<{
  title: string
  slug: string
  excerpt: string | null
  content: string
  cover_url: string | null
  cover_alt: string | null
  category: string | null
  tags: string[]
  author_name: string | null
  author_role: string | null
  status: 'draft' | 'published'
  featured: boolean
  published_at: string | null
  seo_title: string | null
  seo_description: string | null
}>

export const blogKeys = {
  list: (p: object) => ['blog', 'list', p] as const,
  featured: ['blog', 'featured'] as const,
  post: (slug: string) => ['blog', 'post', slug] as const,
  admin: (p: object) => ['blog', 'admin', p] as const,
  adminPost: (id: string) => ['blog', 'admin', 'post', id] as const,
}

export const blogApi = {
  list: (p: { page?: number; category?: string; q?: string; tag?: string; page_size?: number }) =>
    data(http.get<BlogList>('/public/blog/posts', { params: p })),
  featured: () => data(http.get<BlogCard[]>('/public/blog/featured')),
  post: (slug: string) => data(http.get<BlogPost>(`/public/blog/posts/${encodeURIComponent(slug)}`)),
  admin: {
    list: (p: { status?: string; q?: string }) => data(http.get<BlogAdminRow[]>('/admin/blog/posts', { params: p })),
    get: (id: string) => data(http.get<BlogAdminPost>(`/admin/blog/posts/${id}`)),
    create: (body: BlogPostInput) => data(http.post<BlogAdminPost>('/admin/blog/posts', body)),
    update: (id: string, body: BlogPostInput) => data(http.patch<BlogAdminPost>(`/admin/blog/posts/${id}`, body)),
    remove: (id: string) => http.delete(`/admin/blog/posts/${id}`),
    upload: (file: File) => {
      const fd = new FormData()
      fd.append('file', file)
      return data(http.post<{ url: string }>('/admin/blog/images', fd))
    },
  },
}

export const useBlogList = (p: { page?: number; category?: string; q?: string; tag?: string }) =>
  useQuery({ queryKey: blogKeys.list(p), queryFn: () => blogApi.list(p), placeholderData: keepPreviousData })

export const useBlogFeatured = () => useQuery({ queryKey: blogKeys.featured, queryFn: blogApi.featured, staleTime: 5 * 60_000 })

export const useBlogPost = (slug: string) => useQuery({ queryKey: blogKeys.post(slug), queryFn: () => blogApi.post(slug), retry: false })
