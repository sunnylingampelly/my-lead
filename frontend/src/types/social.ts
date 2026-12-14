/** Messenger and Instagram DMs: connected Facebook Pages and the social conversations of the unified inbox. */
import type { SocialInboxItem } from './chat'

export interface SocialAccount {
  id: string
  status: 'connected' | 'error' | 'disconnected'
  page_id: string | null
  page_name: string | null
  ig_user_id: string | null
  ig_username: string | null
  simulated: boolean
  messenger_enabled: boolean
  instagram_enabled: boolean
  last_error: string | null
  last_message_at: string | null
  created_at: string
}

export interface SocialOverview {
  /** Real Facebook Pages (Meta approved the app) rather than a test Page. */
  live: boolean
  accounts: SocialAccount[]
  /** Signed in with Facebook; a Page still has to be chosen. */
  choosing_page: boolean
  webhook_url: string
}

export interface SocialPageChoice {
  id: string
  name: string
  ig_username: string | null
  in_use: boolean
}

export interface SocialMessage {
  id: string
  direction: 'in' | 'out'
  body: string | null
  attachments: { index: number; type: 'image' | 'video' | 'audio' | 'file'; mime_type: string | null }[]
  status: 'received' | 'sending' | 'sent' | 'delivered' | 'read' | 'failed'
  error: string | null
  /** HUMAN_AGENT: sent between 24 hours and 7 days after their last message. */
  tag: string | null
  created_at: string
  author: { id: string; full_name: string } | null
}

export interface SocialConversationDetail extends SocialInboxItem {
  messages: SocialMessage[]
  account: { id: string; page_name: string | null; ig_username: string | null; simulated: boolean } | null
  /** open: free-form reply; human_agent: tagged reply (24 h to 7 days); closed: wait for them to write. */
  reply_mode: 'open' | 'human_agent' | 'closed'
  window_expires_at: string | null
  blocked: { code: string; message: string } | null
  contact: { id: string; name: string | null; email: string | null; phone: string | null; company: string | null; lifecycle_stage: string; lead_score: number; owner: { id: string; full_name: string } | null } | null
  can_reply: boolean
}
