import { useQuery } from '@tanstack/react-query'
import { http } from './client'
import type {
  WaAudience,
  WaCampaign,
  WaConversation,
  WaConversationDetail,
  WaConversationPage,
  WaCost,
  WaEstimate,
  WaHeaderUpload,
  WaMessage,
  WaRecipient,
  WaStatus,
  WaTemplate,
  WaTemplateInput,
  WaVariables,
} from '@/types/whatsapp'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const whatsappApi = (appId: string) => {
  const b = `/apps/${appId}/whatsapp`
  return {
    // Connection
    status: () => data(http.get<WaStatus>(b)),
    connect: () => data(http.post<{ url: string }>(`${b}/connect`)),
    connectTest: () => data(http.post<WaStatus>(`${b}/connect-test`)),
    disconnect: () => data(http.delete(b)),

    // Templates
    templates: (status?: string) => data(http.get<WaTemplate[]>(`${b}/templates`, { params: status ? { status } : {} })),
    template: (id: string) => data(http.get<WaTemplate>(`${b}/templates/${id}`)),
    createTemplate: (body: WaTemplateInput) => data(http.post<WaTemplate>(`${b}/templates`, body)),
    updateTemplate: (id: string, body: Partial<Omit<WaTemplateInput, 'name' | 'language' | 'submit'>>) =>
      data(http.patch<WaTemplate>(`${b}/templates/${id}`, body)),
    submitTemplate: (id: string) => data(http.post<WaTemplate>(`${b}/templates/${id}/submit`)),
    syncTemplates: () => data(http.post<{ updated: number }>(`${b}/templates/sync`)),
    deleteTemplate: (id: string) => data(http.delete(`${b}/templates/${id}`)),
    /** A photo (JPG, PNG), MP4 video or PDF for a template header; save the template with the returned token. */
    uploadHeaderMedia: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return data(http.post<WaHeaderUpload>(`${b}/templates/header-media`, form, { timeout: 120_000 }))
    },
    /** A template's saved header file, for the preview. */
    headerMediaBlob: (id: string) => data(http.get<Blob>(`${b}/templates/${id}/header-media`, { responseType: 'blob', timeout: 120_000 })),

    // Inbox
    conversations: (p: { filter: string; q?: string; limit?: number; offset?: number }) =>
      data(http.get<WaConversationPage>(`${b}/conversations`, { params: Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== '')) })),
    conversation: (id: string) => data(http.get<WaConversationDetail>(`${b}/conversations/${id}`)),
    reply: (id: string, text: string) => data(http.post<WaMessage>(`${b}/conversations/${id}/reply`, { text })),
    /** A photo, document, video or audio file (inside the 24-hour window). */
    sendMedia: (id: string, file: File, caption?: string) => {
      const form = new FormData()
      form.append('file', file)
      if (caption?.trim()) form.append('caption', caption.trim())
      return data(http.post<WaMessage>(`${b}/conversations/${id}/media`, form, { timeout: 120_000 }))
    },
    /** A message's photo or file as a Blob (the access token is in memory, so a plain <img src> can't be used). */
    mediaBlob: (messageId: string) => data(http.get<Blob>(`${b}/messages/${messageId}/media`, { responseType: 'blob', timeout: 120_000 })),
    sendTemplate: (id: string, template_id: string, variables: WaVariables) =>
      data(http.post<WaMessage>(`${b}/conversations/${id}/send-template`, { template_id, variables })),
    setStatus: (id: string, status: 'open' | 'closed') => data(http.post<WaConversation>(`${b}/conversations/${id}/status`, { status })),
    assign: (id: string, user_id: string | null) => data(http.post<WaConversation>(`${b}/conversations/${id}/assign`, { user_id })),
    /** One approved template to one contact (from the contact's page). */
    sendToContact: (contact_id: string, template_id: string, variables: WaVariables) =>
      data(http.post<WaMessage & { conversation_id: string }>(`${b}/send-template`, { contact_id, template_id, variables })),

    // Broadcasts (Pro)
    campaigns: (p: { status?: string; limit?: number; offset?: number } = {}) =>
      data(http.get<{ items: WaCampaign[]; total: number }>(`${b}/campaigns`, { params: Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== '')) })),
    campaign: (id: string) => data(http.get<WaCampaign>(`${b}/campaigns/${id}`)),
    createCampaign: (body: { name?: string; template_id?: string | null; variables?: WaVariables; audience?: WaAudience }) =>
      data(http.post<WaCampaign>(`${b}/campaigns`, body)),
    updateCampaign: (id: string, body: { name?: string; template_id?: string | null; variables?: WaVariables; audience?: WaAudience }) =>
      data(http.patch<WaCampaign>(`${b}/campaigns/${id}`, body)),
    deleteCampaign: (id: string) => data(http.delete(`${b}/campaigns/${id}`)),
    estimate: (audience: WaAudience, template_id?: string | null) =>
      data(http.post<WaEstimate & { cost: WaCost }>(`${b}/campaigns/estimate`, { audience, template_id: template_id || null })),
    send: (id: string) => data(http.post<WaCampaign>(`${b}/campaigns/${id}/send`)),
    schedule: (id: string, scheduled_at: string, timezone: string) =>
      data(http.post<WaCampaign>(`${b}/campaigns/${id}/schedule`, { scheduled_at, timezone })),
    action: (id: string, action: 'unschedule' | 'pause' | 'resume' | 'cancel') => data(http.post<WaCampaign>(`${b}/campaigns/${id}/${action}`)),
    recipients: (id: string, p: { status?: string; limit?: number; offset?: number } = {}) =>
      data(http.get<{ total: number; items: WaRecipient[] }>(`${b}/campaigns/${id}/recipients`, { params: Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== '')) })),

    // Test number tools
    testInbound: (body: { phone: string; text: string; name?: string | null }) =>
      data(http.post<{ conversation_id: string | null }>(`${b}/test/inbound`, body)),
    testReceipts: (status: 'delivered' | 'read') => data(http.post<{ updated: number }>(`${b}/test/receipts`, null, { params: { status } })),
    testOutbox: (limit = 50) => data(http.get<{ items: Record<string, unknown>[] }>(`${b}/test/outbox`, { params: { limit } })),
  }
}

export const wqk = {
  all: (appId: string) => ['whatsapp', appId] as const,
  status: (appId: string) => ['whatsapp', appId, 'status'] as const,
  templates: (appId: string) => ['whatsapp', appId, 'templates'] as const,
  conversations: (appId: string) => ['whatsapp', appId, 'conversations'] as const,
  conversation: (appId: string, id: string) => ['whatsapp', appId, 'conversation', id] as const,
  campaigns: (appId: string) => ['whatsapp', appId, 'campaigns'] as const,
  campaign: (appId: string, id: string) => ['whatsapp', appId, 'campaign', id] as const,
  recipients: (appId: string, id: string) => ['whatsapp', appId, 'campaign', id, 'recipients'] as const,
  outbox: (appId: string) => ['whatsapp', appId, 'outbox'] as const,
}

export function useWhatsAppStatus(appId: string, enabled = true) {
  return useQuery({ queryKey: wqk.status(appId), queryFn: () => whatsappApi(appId).status(), staleTime: 30_000, enabled })
}

export function useWhatsAppTemplates(appId: string, enabled = true) {
  return useQuery({ queryKey: wqk.templates(appId), queryFn: () => whatsappApi(appId).templates(), staleTime: 30_000, enabled })
}

/** Templates Meta has approved: the only ones that can be sent. */
export function useApprovedTemplates(appId: string, enabled = true) {
  const q = useWhatsAppTemplates(appId, enabled)
  return { ...q, data: q.data?.filter((t) => t.status === 'approved') }
}
