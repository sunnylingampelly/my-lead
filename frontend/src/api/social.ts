import { http } from './client'
import type { SocialConversationDetail, SocialMessage, SocialOverview, SocialPageChoice } from '@/types/social'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export const socialApi = (appId: string) => {
  const b = `/apps/${appId}/social`
  const c = `/apps/${appId}/chat/inbox/social`
  return {
    overview: () => data(http.get<SocialOverview>(b)),
    connect: () => data(http.post<{ url: string }>(`${b}/connect`)),
    connectTest: () => data(http.post<SocialOverview>(`${b}/connect-test`)),
    pages: () => data(http.get<SocialPageChoice[]>(`${b}/pages`)),
    choosePage: (page_id: string) => data(http.post<SocialOverview>(`${b}/page`, { page_id })),
    setChannels: (id: string, body: { messenger_enabled?: boolean; instagram_enabled?: boolean }) =>
      data(http.patch<SocialOverview>(`${b}/accounts/${id}`, body)),
    disconnect: (id: string) => data(http.delete<SocialOverview>(`${b}/accounts/${id}`)),
    simulate: (id: string, body: { channel?: 'messenger' | 'instagram'; text?: string; name?: string; conversation_id?: string }) =>
      data(http.post<{ conversation_id: string }>(`${b}/accounts/${id}/simulate`, body)),

    conversation: (id: string) => data(http.get<SocialConversationDetail>(`${c}/${id}`)),
    reply: (id: string, body: string) => data(http.post<SocialMessage>(`${c}/${id}/messages`, { body })),
    assign: (id: string, user_id: string | null) => data(http.post<SocialConversationDetail>(`${c}/${id}/assign`, { user_id })),
    close: (id: string) => data(http.post<SocialConversationDetail>(`${c}/${id}/close`)),
    reopen: (id: string) => data(http.post<SocialConversationDetail>(`${c}/${id}/reopen`)),
    read: (id: string) => data(http.post(`${c}/${id}/read`)),
    saveContact: (id: string, body: { name?: string; email?: string; phone?: string }) =>
      data(http.post<SocialConversationDetail>(`${c}/${id}/contact`, body)),
    attachmentBlob: (messageId: string, index: number) =>
      data(http.get<Blob>(`${c}/messages/${messageId}/attachments/${index}`, { responseType: 'blob', timeout: 120_000 })),
  }
}

export const sqk = {
  overview: (appId: string) => ['social', appId, 'overview'] as const,
  pages: (appId: string) => ['social', appId, 'pages'] as const,
  conversation: (appId: string, id: string) => ['chat', appId, 'inbox', 'social', id] as const,
}
