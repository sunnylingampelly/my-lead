import { http } from './client'

export type AiWritePurpose = 'campaign' | 'one_off' | 'form_autoreply' | 'outreach'
export type AiRewriteStyle = 'shorter' | 'friendlier' | 'formal' | 'grammar' | 'hindi'
export type AiTone = 'friendly' | 'professional' | 'persuasive' | 'casual' | 'festive' | 'urgent'

export interface AiWriteRequest {
  purpose: AiWritePurpose
  action: 'subjects' | 'rewrite' | 'draft'
  text?: string
  style?: AiRewriteStyle
  brief?: string
  tone?: AiTone
  language?: string
  format?: 'html' | 'text'
  context?: string
}

export interface AiWriteResult {
  subjects?: string[]
  text?: string | null
  html?: string | null
  subject?: string | null
  simulated: boolean
  charge: { amount: number; currency: string; cost_usd: number } | null
}

/** Write with AI (metered from the wallet; simulated and free when the platform has no AI key). */
export const aiWritingApi = (appId: string) => ({
  write: (body: AiWriteRequest) => http.post<AiWriteResult>(`/apps/${appId}/ai-writing`, body).then((r) => r.data),
})
