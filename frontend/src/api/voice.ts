import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { http } from './client'
import type { Page } from '@/types/api'
import type { CampaignAudience, Estimate, RecipientIds } from '@/types/email'
import type {
  AgentReply,
  AgentTemplate,
  CallEvaluation,
  ChatMessage,
  VoiceAgent,
  VoiceAgentListItem,
  VoiceCallDetail,
  VoiceAudio,
  VoiceCall,
  VoiceCampaign,
  VoiceCampaignListItem,
  VoiceOptions,
  VoiceOverview,
  VoicePreview,
  VoiceReadiness,
  VoiceReport,
  DltConfig,
} from '@/types/voice'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)
const clean = (p: object) => ({ params: Object.fromEntries(Object.entries(p).filter(([, v]) => v)) })
type Paging = { page: number; page_size: number; status?: string; search?: string }

export const voiceApi = (appId: string) => {
  const b = `/apps/${appId}/voice`
  return {
    overview: () => data(http.get<VoiceOverview>(`${b}/overview`)),
    // The TRAI DLT registration (India) is stored per application under its original path.
    registration: () => data(http.get<DltConfig>(`/apps/${appId}/sms/registration`)),
    updateRegistration: (body: Partial<DltConfig> & { attest?: boolean }) => data(http.put<DltConfig>(`/apps/${appId}/sms/registration`, body)),
    options: () => data(http.get<VoiceOptions>(`${b}/options`)),

    audio: () => data(http.get<VoiceAudio[]>(`${b}/audio`)),
    uploadAudio: (file: File, name: string) => {
      const form = new FormData()
      form.append('file', file)
      form.append('name', name)
      return data(http.post<VoiceAudio>(`${b}/audio/upload`, form))
    },
    createTts: (body: { name: string; tts_text: string; tts_language: string; tts_voice: string }) => data(http.post<VoiceAudio>(`${b}/audio/tts`, body)),
    updateAudio: (id: string, body: Partial<VoiceAudio>) => data(http.patch<VoiceAudio>(`${b}/audio/${id}`, body)),
    deleteAudio: (id: string) => data(http.delete(`${b}/audio/${id}`)),

    campaigns: (p: Paging) => data(http.get<Page<VoiceCampaignListItem>>(`${b}/campaigns`, clean(p))),
    campaign: (id: string) => data(http.get<VoiceCampaign>(`${b}/campaigns/${id}`)),
    createCampaign: (body: { name: string; category?: string; agent_id?: string | null; audience?: CampaignAudience }) => data(http.post<VoiceCampaign>(`${b}/campaigns`, body)),
    recipientIds: (id: string, status?: string) => data(http.get<RecipientIds>(`${b}/campaigns/${id}/recipients/ids`, { params: status ? { status } : {} })),
    updateCampaign: (id: string, body: Partial<VoiceCampaign>) => data(http.patch<VoiceCampaign>(`${b}/campaigns/${id}`, body)),
    deleteCampaign: (id: string) => data(http.delete(`${b}/campaigns/${id}`)),
    duplicateCampaign: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/duplicate`)),
    estimate: (audience: CampaignAudience, country?: string | null) => data(http.post<Estimate>(`${b}/campaigns/estimate`, { ...audience, country })),
    readiness: (id: string) => data(http.get<VoiceReadiness>(`${b}/campaigns/${id}/readiness`)),
    preview: (id: string) => data(http.get<VoicePreview>(`${b}/campaigns/${id}/preview`)),
    test: (id: string, phones: string[]) => data(http.post<{ calls: TestCallOut[] }>(`${b}/campaigns/${id}/test`, { phones })),
    getTestCall: (id: string, callId: string) => data(http.get<TestCallOut>(`${b}/campaigns/${id}/test/${callId}`)),
    schedule: (id: string, scheduled_at: string, timezone: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/schedule`, { scheduled_at, timezone })),
    unschedule: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/unschedule`)),
    send: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/send`)),
    pause: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/pause`)),
    resume: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/resume`)),
    cancel: (id: string) => data(http.post<VoiceCampaign>(`${b}/campaigns/${id}/cancel`)),
    report: (id: string) => data(http.get<VoiceReport>(`${b}/campaigns/${id}/report`)),
    calls: (id: string, p: Paging) => data(http.get<Page<VoiceCall>>(`${b}/campaigns/${id}/calls`, clean(p))),
    call: (id: string, callId: string) => data(http.get<VoiceCallDetail>(`${b}/campaigns/${id}/calls/${callId}`)),

    aiStatus: () => data(http.get<{ configured: boolean; model: string }>(`${b}/ai/status`)),
    agentTemplates: () => data(http.get<AgentTemplate[]>(`${b}/agents/templates`)),
    agents: () => data(http.get<VoiceAgentListItem[]>(`${b}/agents`)),
    agent: (id: string) => data(http.get<VoiceAgent>(`${b}/agents/${id}`)),
    createAgent: (body: { name: string; template?: string | null }) => data(http.post<VoiceAgent>(`${b}/agents`, body)),
    updateAgent: (id: string, body: Partial<VoiceAgent>) => data(http.patch<VoiceAgent>(`${b}/agents/${id}`, body)),
    deleteAgent: (id: string) => data(http.delete(`${b}/agents/${id}`)),
    duplicateAgent: (id: string) => data(http.post<VoiceAgent>(`${b}/agents/${id}/duplicate`)),
    activateAgent: (id: string) => data(http.post<VoiceAgent>(`${b}/agents/${id}/activate`)),
    deactivateAgent: (id: string) => data(http.post<VoiceAgent>(`${b}/agents/${id}/deactivate`)),
    testAgent: (id: string, messages: ChatMessage[], first_name?: string) =>
      data(http.post<AgentReply>(`${b}/agents/${id}/test`, { messages, contact: first_name ? { first_name } : null })),
    evaluateAgent: (id: string, messages: ChatMessage[]) => data(http.post<CallEvaluation>(`${b}/agents/${id}/test/evaluate`, { messages })),

    connections: () => data(http.get<{ meta: ConnectionsMeta; items: VoiceConnection[] }>(`${b}/connections`)),
    connect: (body: { provider: string; label?: string | null; credentials: Record<string, string>; region?: string | null }) =>
      data(http.post<VoiceConnection>(`${b}/connections`, body)),
    updateConnection: (id: string, body: { label?: string | null; credentials?: Record<string, string>; region?: string | null }) =>
      data(http.patch<VoiceConnection>(`${b}/connections/${id}`, body)),
    checkConnection: (id: string) => data(http.post<VoiceConnection>(`${b}/connections/${id}/check`)),
    syncConnection: (id: string) => data(http.post<{ added: number; note?: string; connection: VoiceConnection }>(`${b}/connections/${id}/sync`)),
    disconnect: (id: string) => data(http.delete(`${b}/connections/${id}`)),
    addNumber: (id: string, body: { number: string; kind?: string | null; label?: string | null }) =>
      data(http.post<YourNumber>(`${b}/connections/${id}/numbers`, body)),
    updateNumber: (id: string, body: { kind?: string; label?: string | null; outbound?: boolean }) => data(http.patch<YourNumber>(`${b}/numbers/${id}`, body)),
    removeNumber: (id: string) => data(http.delete(`${b}/numbers/${id}`)),
    shop: (check = false) => data(http.get<ShopStatus>(`${b}/shop`, { params: check ? { check: true } : {} })),
    startKyc: (body: { business_type: string }) =>
      data(http.post<{ url: string | null; kyc_status: string }>(`${b}/shop/kyc`, body)),
    searchNumbers: (q?: string) => data(http.get<{ items: ShopNumber[] }>(`${b}/shop/numbers`, { params: q ? { q } : {} })),
    buyNumber: (body: { number: string; label?: string | null }) => data(http.post<YourNumber>(`${b}/shop/numbers`, body)),
    payNumber: (id: string) => data(http.post<YourNumber>(`${b}/shop/numbers/${id}/pay`)),
  }
}

export const vqk = {
  all: (appId: string) => ['voice', appId] as const,
  overview: (appId: string) => ['voice', appId, 'overview'] as const,
  registration: (appId: string) => ['voice', appId, 'registration'] as const,
  options: (appId: string) => ['voice', appId, 'options'] as const,
  agents: (appId: string) => ['voice', appId, 'agents'] as const,
  agent: (appId: string, id: string) => ['voice', appId, 'agent', id] as const,
  aiStatus: (appId: string) => ['voice', appId, 'ai-status'] as const,
  audio: (appId: string) => ['voice', appId, 'audio'] as const,
  campaigns: (appId: string, p: object) => ['voice', appId, 'campaigns', p] as const,
  campaign: (appId: string, id: string) => ['voice', appId, 'campaign', id] as const,
  readiness: (appId: string, id: string) => ['voice', appId, 'readiness', id] as const,
  preview: (appId: string, id: string) => ['voice', appId, 'preview', id] as const,
  report: (appId: string, id: string) => ['voice', appId, 'report', id] as const,
  connections: (appId: string) => ['voice', appId, 'connections'] as const,
  shop: (appId: string) => ['voice', appId, 'shop'] as const,
}

const LIVE = ['queued', 'sending']

export const useDltRegistration = (appId: string) => useQuery({ queryKey: vqk.registration(appId), queryFn: () => voiceApi(appId).registration() })
export const useVoiceOverview = (appId: string) => useQuery({ queryKey: vqk.overview(appId), queryFn: () => voiceApi(appId).overview(), refetchOnMount: 'always' })
export const useVoiceOptions = (appId: string) => useQuery({ queryKey: vqk.options(appId), queryFn: () => voiceApi(appId).options(), staleTime: 300_000 })
export const useAgents = (appId: string) => useQuery({ queryKey: vqk.agents(appId), queryFn: () => voiceApi(appId).agents() })
export const useAiStatus = (appId: string) => useQuery({ queryKey: vqk.aiStatus(appId), queryFn: () => voiceApi(appId).aiStatus(), staleTime: 300_000 })
export const useAudio = (appId: string) => useQuery({ queryKey: vqk.audio(appId), queryFn: () => voiceApi(appId).audio() })
export const useVoiceCampaigns = (appId: string, p: Paging) =>
  useQuery({
    queryKey: vqk.campaigns(appId, p),
    queryFn: () => voiceApi(appId).campaigns(p),
    placeholderData: keepPreviousData,
    refetchInterval: (q) => (q.state.data?.items.some((c) => LIVE.includes(c.status)) ? 3000 : false),
  })
export const useVoiceCampaign = (appId: string, id: string) =>
  useQuery({
    queryKey: vqk.campaign(appId, id),
    queryFn: () => voiceApi(appId).campaign(id),
    refetchInterval: (q) => (q.state.data && LIVE.includes(q.state.data.status) ? 2500 : false),
  })
export const useVoiceShop = (appId: string, check = false) =>
  useQuery({ queryKey: [...vqk.shop(appId), check], queryFn: () => voiceApi(appId).shop(check) })
export const useVoiceConnections = (appId: string) => useQuery({ queryKey: vqk.connections(appId), queryFn: () => voiceApi(appId).connections() })
export const useVoiceReport = (appId: string, id: string, live: boolean) =>
  useQuery({ queryKey: vqk.report(appId, id), queryFn: () => voiceApi(appId).report(id), refetchInterval: live ? 2500 : 15_000 })

/** One of the business's own phone numbers, held in its Exotel, Plivo or Twilio account. */
export interface YourNumber {
  id: string
  number: string
  label: string | null
  country: string
  kind: string
  kind_label: string
  /** Campaigns may call from it. */
  outbound: boolean
  status: string
  connection_id: string | null
  /** Bought in Lead Orbit: the monthly rent from the wallet, paid until, and whether this month's rent failed. */
  monthly_price: number | null
  currency: string | null
  paid_until: string | null
  unpaid: boolean
  /** The AI agent answering calls to it, if any. */
  inbound: { id: string; name: string; status: string } | null
}

/** The business's own account with a phone provider. Lead Orbit never sees more than the masked account id. */
export interface VoiceConnection {
  id: string
  provider: 'exotel' | 'plivo' | 'twilio' | 'vobiz'
  provider_name: string
  /** Lead Orbit's own account for numbers bought in the app (can't be edited or disconnected). */
  managed: boolean
  kyc_status: string | null
  label: string | null
  account: string | null
  region: string | null
  status: 'active' | 'error'
  error: string | null
  checked_at: string | null
  created_at: string
  /** Exotel only, for members who can edit voice: the address to paste into a Voicebot applet (it holds a secret). */
  inbound_url: string | null
  numbers: YourNumber[]
}

/** Buying numbers in Lead Orbit: whether it's on, and the workspace's KYC. */
export interface ShopStatus {
  available: boolean
  simulated: boolean
  connection_id: string | null
  kyc_status: 'not_started' | 'pending' | 'verified' | 'rejected'
  business_type: string | null
  business_types: { key: string; label: string; needs: string }[]
  minute_extra: number
  currency: string
  grace_days: number
}

export interface ShopNumber {
  number: string
  region: string
  monthly_price: number
  currency: string
}

export interface ConnectionsMeta {
  providers: { key: string; name: string; fields: { key: string; label: string; secret: boolean }[]; regions: string[] | null }[]
  kinds: Record<string, { key: string; label: string }[]>
  live: boolean
  price: Record<string, { per_minute: number; currency: string }>
}

/** A test call to your own phone with the campaign's AI agent. */
export interface TestCallOut {
  id: string
  to: string
  from: string | null
  status: string
  simulated: boolean
  answered_by: string | null
  duration_seconds: number
  cost: number | null
  transcript: { role: string; text: string }[]
  summary: string | null
  interest: string | null
  /** The post-call summary step has run (whether or not it produced a summary). */
  summary_done: boolean
  error: string | null
}
