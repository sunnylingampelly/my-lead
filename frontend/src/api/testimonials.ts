import { useQuery } from '@tanstack/react-query'
import { http } from './client'

/** A customer's testimonial (services/testimonials.py). */
export interface Testimonial {
  id: string
  stars: number
  text: string
  name: string
  role: string | null
  company: string | null
  consent: boolean
  status: 'pending' | 'approved' | 'hidden'
  featured: boolean
  created_at: string
  updated_at: string
  approved_at: string | null
}

export interface MyTestimonial {
  testimonial: Testimonial | null
  defaults: { name: string; company: string | null }
  can_write: boolean
}

export interface TestimonialIn {
  stars: number
  text: string
  name: string
  role?: string | null
  company?: string | null
  consent: boolean
}

export interface AdminTestimonial extends Testimonial {
  email: string | null
  organization: string | null
}

/** Approved testimonials, as the website shows them. */
export interface PublicTestimonial {
  text: string
  name: string
  role: string | null
  stars: number
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const testimonialsApi = {
  mine: () => data(http.get<MyTestimonial>('/testimonials/mine')),
  save: (body: TestimonialIn) => data(http.put<MyTestimonial>('/testimonials/mine', body)),
  remove: () => data(http.delete<{ deleted: boolean }>('/testimonials/mine')),
  adminList: (status?: string) =>
    data(http.get<{ items: AdminTestimonial[]; counts: Record<string, number> }>('/admin/testimonials', { params: status ? { status } : {} })),
  moderate: (id: string, body: { status?: 'pending' | 'approved' | 'hidden'; featured?: boolean }) =>
    data(http.patch<Testimonial>(`/admin/testimonials/${id}`, body)),
  public: () => data(http.get<{ items: PublicTestimonial[] }>('/public/testimonials')),
}

export const useMyTestimonial = () => useQuery({ queryKey: ['testimonials', 'mine'], queryFn: testimonialsApi.mine })
export const useAdminTestimonials = (status?: string) =>
  useQuery({ queryKey: ['admin', 'testimonials', status ?? 'all'], queryFn: () => testimonialsApi.adminList(status) })
export const usePublicTestimonials = () =>
  useQuery({ queryKey: ['public', 'testimonials'], queryFn: testimonialsApi.public, staleTime: 5 * 60_000, retry: false })
