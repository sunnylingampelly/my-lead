/** Quotations and UPI payment requests on deals. */
import { http } from './client'

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data)

export interface QuoteItem {
  name: string
  description?: string | null
  quantity: number
  unit?: string | null
  unit_price: number
  discount_pct?: number
  tax_pct?: number
  hsn?: string | null
  amount?: number
}

export interface QuoteParty {
  name?: string | null
  company?: string | null
  email?: string | null
  phone?: string | null
  gstin?: string | null
  address?: string | null
}

export type QuoteStatus = 'draft' | 'sent' | 'accepted' | 'declined' | 'expired'

export interface Quote {
  id: string
  deal_id: string
  number: string
  revision: number
  title: string
  status: QuoteStatus
  currency: string
  items: QuoteItem[]
  subtotal: number
  discount_total: number
  tax_total: number
  tax_lines: { label: string; amount: number }[]
  total: number
  buyer: QuoteParty
  seller: QuoteParty
  notes: string | null
  terms: string | null
  valid_until: string | null
  public_url: string
  sent_at: string | null
  viewed_at: string | null
  accepted_at: string | null
  accepted_by: string | null
  declined_at: string | null
  decline_reason: string | null
  payment_request_id: string | null
  created_at: string
}

export interface QuoteInput {
  title?: string
  items?: QuoteItem[]
  buyer?: QuoteParty
  notes?: string | null
  terms?: string | null
  valid_until?: string | null
}

export type PaymentStatus = 'pending' | 'claimed' | 'paid' | 'cancelled'

export interface PaymentRequest {
  id: string
  deal_id: string
  quote_id: string | null
  amount: number
  currency: string
  note: string | null
  upi_id: string
  status: PaymentStatus
  reference: string | null
  payer_name: string | null
  claimed_at: string | null
  paid_at: string | null
  confirmed_by_name: string | null
  url: string
  created_at: string
}

export interface QuoteSettings {
  business_name: string | null
  address: string | null
  gstin: string | null
  email: string | null
  phone: string | null
  prefix: string
  next_number: number
  validity_days: number
  default_tax_pct: number
  terms: string | null
  upi_id: string | null
  payee_name: string | null
  /** Accepted quotes move the deal forward (and set its amount); full payment marks it won. */
  auto_deal_rules: boolean
}

export const quotesApi = (appId: string) => {
  const b = `/apps/${appId}/crm`
  return {
    settings: () => data(http.get<QuoteSettings>(`${b}/quote-settings`)),
    updateSettings: (body: Partial<QuoteSettings>) => data(http.patch<QuoteSettings>(`${b}/quote-settings`, body)),
    forDeal: (dealId: string) =>
      data(http.get<{ quotes: Quote[]; payment_requests: PaymentRequest[]; settings: QuoteSettings }>(`${b}/deals/${dealId}/quotes`)),
    create: (dealId: string, body: QuoteInput) => data(http.post<Quote>(`${b}/deals/${dealId}/quotes`, body)),
    update: (id: string, body: QuoteInput) => data(http.patch<Quote>(`${b}/quotes/${id}`, body)),
    remove: (id: string) => data(http.delete(`${b}/quotes/${id}`)),
    duplicate: (id: string) => data(http.post<Quote>(`${b}/quotes/${id}/duplicate`)),
    send: (id: string) => data(http.post<{ quote: Quote; email: { subject: string; body: string } }>(`${b}/quotes/${id}/send`)),
    pdfUrl: (id: string) => `${b}/quotes/${id}/pdf`,
    createPayment: (dealId: string, amount: number, note?: string) =>
      data(http.post<PaymentRequest>(`${b}/deals/${dealId}/payment-requests`, { amount, note: note || null })),
    paymentAction: (id: string, action: 'confirm' | 'reject' | 'cancel') => data(http.post<PaymentRequest>(`${b}/payment-requests/${id}/${action}`)),
  }
}

export const quoteKey = (appId: string, dealId: string) => ['crm', appId, 'quotes', dealId] as const
