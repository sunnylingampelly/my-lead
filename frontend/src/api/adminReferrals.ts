import { http } from './client'

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export type ReferralFilter = 'flagged' | 'review' | 'pending' | 'qualified' | 'rewarded' | 'void'

export interface ReferralSignal {
  kind: string
  strength: 'strong' | 'weak'
  label: string
  detail: string
}

export interface AdminReferral {
  id: string
  status: 'pending' | 'qualified' | 'review' | 'rewarded' | 'void'
  void_reason: string | null
  referrer: { id: string; name: string | null }
  referred: { id: string; name: string | null }
  signed_up_at: string
  qualified_at: string | null
  rewarded_at: string | null
  payment: { id: string; amount: number; currency: string } | null
  rewards: { referrer: number | null; referrer_currency: string | null; friend: number | null; friend_currency: string | null }
  signals: ReferralSignal[]
  checked_at: string | null
  decision: 'approved' | 'rejected' | null
  note: string | null
  reviewed_at: string | null
  can_decide: boolean
  result?: string | null
}

export interface AdminReferralPage {
  items: AdminReferral[]
  total: number
  page: number
  page_size: number
  counts: Record<string, number>
}

export const adminReferralsApi = {
  list: (status: ReferralFilter | '', page: number) =>
    data(http.get<AdminReferralPage>('/admin/referrals', { params: { status: status || undefined, page, page_size: 25 } })),
  decide: (id: string, decision: 'approve' | 'reject', note: string) =>
    data(http.post<AdminReferral>(`/admin/referrals/${id}/${decision}`, { note: note || null })),
}
