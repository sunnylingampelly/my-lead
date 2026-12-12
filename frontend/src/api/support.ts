import { useQuery } from '@tanstack/react-query'
import { http } from './client'

export type TicketStatus = 'open' | 'in_progress' | 'waiting' | 'resolved' | 'closed'
export type TicketPriority = 'low' | 'normal' | 'high' | 'urgent'

export const PRIORITY_LABEL: Record<TicketPriority, string> = { low: 'Low', normal: 'Normal', high: 'High', urgent: 'Urgent' }

export interface TicketAttachment {
  id: string
  filename: string
  size: number
  content_type: string
  available: boolean
}

export interface TicketMessage {
  id: string
  author_role: 'customer' | 'staff'
  author_name: string
  body: string
  internal: boolean
  created_at: string
  attachments: TicketAttachment[]
}

export interface TicketBrief {
  id: string
  ref: string
  number: number
  category: string
  category_label: string
  subject: string
  status: TicketStatus
  status_label: string
  priority: TicketPriority
  created_at: string
  last_activity_at: string
  /** Customers: a staff reply they haven't opened. Staff: a new ticket or customer reply. */
  unread: boolean
}

export interface Ticket extends TicketBrief {
  messages: TicketMessage[]
  resolved_at: string | null
}

export interface AdminTicketRow extends TicketBrief {
  requester: { name: string | null; email: string }
  organization: string | null
  assigned_to: string | null
}

export interface AdminTicket extends Ticket {
  organization: { id: string; name: string } | null
  application: { id: string; name: string } | null
  requester: { id: string | null; name: string | null; email: string }
  assigned_to: { id: string; name: string } | null
  page_url: string | null
  user_agent: string | null
  /** Minutes from the request to staff's first reply; null until answered. */
  first_response_minutes: number | null
}

export interface SavedReply {
  id: string
  title: string
  body: string
}

export interface SupportOptions {
  categories: { key: string; label: string }[]
  max_files: number
  max_file_mb: number
  file_types: string[]
}

export interface NewTicket {
  category: string
  subject: string
  description: string
  priority: TicketPriority
  organization_id?: string | null
  application_id?: string | null
  page_url?: string | null
  files: File[]
}

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

function form(fields: Record<string, string | boolean | null | undefined>, files: File[] = []) {
  const f = new FormData()
  for (const [k, v] of Object.entries(fields)) if (v !== null && v !== undefined && v !== '') f.append(k, String(v))
  for (const file of files) f.append('files', file)
  return f
}

const upload = { timeout: 300_000 }

export const supportApi = {
  options: () => data(http.get<SupportOptions>('/support/categories')),
  list: () => data(http.get<TicketBrief[]>('/support/tickets')),
  get: (id: string) => data(http.get<Ticket>(`/support/tickets/${id}`)),
  create: ({ files, ...body }: NewTicket) => data(http.post<Ticket>('/support/tickets', form(body, files), upload)),
  reply: (id: string, body: string, files: File[]) => data(http.post<Ticket>(`/support/tickets/${id}/messages`, form({ body }, files), upload)),
  resolve: (id: string) => data(http.post<Ticket>(`/support/tickets/${id}/resolve`)),
}

export interface AdminTicketFilters {
  status?: string
  category?: string
  q?: string
  assigned_to_id?: string
  limit?: number
  offset?: number
}

export const adminSupportApi = {
  list: (f: AdminTicketFilters) =>
    data(
      http.get<{
        items: AdminTicketRow[]
        total: number
        counts: Record<TicketStatus, number>
        unread: number
        first_response: { median_minutes: number | null; answered: number }
      }>('/admin/support-tickets', { params: f }),
    ),
  savedReplies: () => data(http.get<SavedReply[]>('/admin/support-tickets/saved-replies')),
  addSavedReply: (body: { title: string; body: string }) => data(http.post<SavedReply>('/admin/support-tickets/saved-replies', body)),
  editSavedReply: (id: string, body: { title: string; body: string }) => data(http.put<SavedReply>(`/admin/support-tickets/saved-replies/${id}`, body)),
  removeSavedReply: (id: string) => http.delete(`/admin/support-tickets/saved-replies/${id}`),
  get: (id: string) => data(http.get<AdminTicket>(`/admin/support-tickets/${id}`)),
  reply: (id: string, body: string, opts: { internal: boolean; status?: string | null }, files: File[]) =>
    data(http.post<AdminTicket>(`/admin/support-tickets/${id}/messages`, form({ body, internal: opts.internal, status: opts.status }, files), upload)),
  update: (id: string, body: { status?: TicketStatus; priority?: TicketPriority; assigned_to_id?: string; unassign?: boolean }) =>
    data(http.patch<AdminTicket>(`/admin/support-tickets/${id}`, body)),
}

export const supportKeys = {
  options: ['support', 'options'] as const,
  mine: ['support', 'mine'] as const,
  one: (id: string) => ['support', 'ticket', id] as const,
  admin: (f: AdminTicketFilters) => ['admin', 'support-tickets', f] as const,
  adminOne: (id: string) => ['admin', 'support-ticket', id] as const,
  savedReplies: ['admin', 'support-saved-replies'] as const,
}

export function useSupportOptions() {
  return useQuery({ queryKey: supportKeys.options, queryFn: supportApi.options, staleTime: 60 * 60_000 })
}

/** "2h 15m", "3d 4h", "12m". */
export function duration(minutes: number) {
  if (minutes < 60) return `${minutes}m`
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)}h${minutes % 60 ? ` ${minutes % 60}m` : ''}`
  const d = Math.floor(minutes / (24 * 60))
  const h = Math.floor((minutes % (24 * 60)) / 60)
  return `${d}d${h ? ` ${h}h` : ''}`
}
