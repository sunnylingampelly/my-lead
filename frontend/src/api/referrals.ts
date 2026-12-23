import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type ReferralStatus = 'pending' | 'qualified' | 'review' | 'rewarded' | 'void'

export interface ReferralTerms {
  reward: number
  friend_reward: number
  min_topup: number
  currency: string
  hold_days: number
  max_per_month: number
  qualify_days: number
}

export interface ReferralRow {
  id: string
  business: string
  status: ReferralStatus
  signed_up_at: string
  reward_at: string | null
  rewarded_at: string | null
  reward: number | null
  currency: string | null
  void_reason: string | null
}

export interface InvitedBy {
  referrer: string | null
  status: ReferralStatus
  reward_at: string | null
  reward: number | null
  currency: string | null
}

export interface ReferralOverview {
  enabled: boolean
  code?: string
  link?: string
  terms: ReferralTerms
  invited_by: InvitedBy | null
  stats?: { signed_up: number; qualified: number; rewarded: number; earned: number }
  referrals?: ReferralRow[]
}

export interface PublicReferral {
  valid: boolean
  referrer?: string
  friend_reward_inr?: number
  min_topup_inr?: number
}

export const referralsApi = {
  overview: (orgId: string) => data(http.get<ReferralOverview>(`/organizations/${orgId}/referrals`)),
  lookup: (code: string) => data(http.get<PublicReferral>(`/public/referrals/${encodeURIComponent(code)}`)),
}
