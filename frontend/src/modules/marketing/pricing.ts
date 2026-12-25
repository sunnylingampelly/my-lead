/**
 * Public pricing: the fetch hook, money formatting and the cost-calculator math.
 * Every number on the marketing site comes from GET /public/pricing (the same settings billing charges
 * with). Nothing here hard-codes a price; the pure functions below take the API's plans and rates.
 */
import { useQuery } from '@tanstack/react-query'
import { http } from '@/api/client'

export type Currency = 'INR' | 'AED' | 'USD'

export const CURRENCIES: readonly Currency[] = ['INR', 'AED', 'USD']
export const CURRENCY_LABEL: Record<Currency, string> = { INR: '₹ INR', AED: 'AED', USD: '$ USD' }
const LOCALE: Record<Currency, string> = { INR: 'en-IN', AED: 'en-AE', USD: 'en-US' }
/** Where each currency's prices apply, for copy like "Rates for India, in rupees". */
export const MARKET_LABEL: Record<Currency, string> = {
  INR: 'for India, in rupees',
  AED: 'for the UAE, in dirhams',
  USD: 'for the US, in dollars',
}

export type LimitKey =
  | 'applications'
  | 'members'
  | 'contacts'
  | 'lead_forms'
  | 'lead_sources'
  | 'chatbots'
  | 'chat_seats'
  | 'voice_agents'
  | 'workflows'
  | 'pipelines'
  | 'booking_pages'
  | 'contact_fields'
  | 'knowledge_sources'
  | 'ai_assistant_messages_per_day'
  | 'ai_agent_runs_per_day'
export type RateKey =
  | 'email'
  | 'voice_ai_minute'
  | 'chat_reply'
  // AI Team is metered (about 3x the AI model's cost) with a minimum per reply/run; "typical" helps budgeting.
  | 'ai_assistant_message_from'
  | 'ai_assistant_message_typical'
  | 'ai_agent_run_from'
  | 'ai_agent_run_typical'
  // WhatsApp: Lead Orbit's fee per template message (the business pays Meta directly); no plan discount.
  | 'whatsapp_marketing'
  | 'whatsapp_utility'

export interface PublicPlan {
  key: string
  name: string
  tagline: string
  price: number
  usage_discount: number
  /** null = unlimited */
  limits: Partial<Record<LimitKey, number | null>>
  features: string[]
  /** Keys of the Pro-only capabilities this plan includes (see PublicPricing.pro_features). */
  includes?: string[]
}

export interface PublicPricing {
  currency: Currency
  /** The one-time welcome credit for a new verified account, in this currency; null when there is none (or payments aren't live). */
  welcome_credit?: number | null
  /** Percent, e.g. 18 (India only; null elsewhere). */
  gst_rate: number | null
  /** UAE: sold to VAT-registered businesses only (TRN), reverse charge, no UAE VAT on the invoice. */
  reverse_charge?: boolean
  /** The market these prices are for. */
  market?: 'IN' | 'AE' | 'US'
  /** Channels open in this market: AI calls are live to Indian and US numbers; the UAE is "coming soon". */
  channels?: Partial<Record<'voice', boolean>>
  /** False: AI calls are coming soon everywhere (VOICE_ENABLED off), not only in this market. */
  voice_enabled?: boolean
  /** False: WhatsApp is switched off on the server (shown as coming soon). */
  whatsapp_enabled?: boolean
  plans: PublicPlan[]
  /** Pro-only capabilities, in display order: what Starter shows with an upgrade prompt. */
  pro_features?: { key: string; label: string }[]
  rates: Record<RateKey, number> & { ai_markup?: number }
  /** Smallest online top-up in this currency. */
  topup_min?: number
  /** Custom plan: Starter plus extra packs and single Pro features, priced per item per month. */
  custom?: CustomCatalogue
  /** Agency plan (client workspaces, client logins, budgets, reports, white label); null until agencies are open. */
  agency?: AgencyCatalogue | null
}

export interface AgencyCatalogue {
  base_price: number
  included_clients: number
  extra_client_price: number
  max_clients: number
  per_client: { key: string; label: string; amount: number }[]
  pro_price: number
  features: string[]
}

export interface CustomLimit {
  key: LimitKey | string
  /** e.g. "team members" (lower case, plural) */
  label: string
  /** What Starter includes. */
  base: number
  /** How much one pack adds. */
  step: number
  max_packs: number
  /** Pro's limit (null = unlimited). */
  pro: number | null
  /** Per pack, per month. */
  price: number
}

export interface CustomCatalogue {
  limits: CustomLimit[]
  features: { key: string; label: string; price: number }[]
  pro_price: number
}

/** A Custom plan being built: extra packs per limit and the Pro features picked. */
export interface CustomPick {
  limits: Record<string, number>
  features: string[]
}

/**
 * Monthly price of a Custom plan.
 * @example customTotal(cat, { limits: { members: 2 }, features: ['lead_scoring'] }) // 2 × 299 + 499 = 1097
 */
export function customTotal(cat: CustomCatalogue, pick: CustomPick) {
  const limits = cat.limits.reduce((s, l) => s + (pick.limits[l.key] ?? 0) * l.price, 0)
  const features = cat.features.reduce((s, f) => s + (pick.features.includes(f.key) ? f.price : 0), 0)
  return tidy(limits + features)
}

/** The cheapest single item, for "From ₹49" copy. */
export function customFrom(cat: CustomCatalogue | undefined) {
  if (!cat) return undefined
  return Math.min(...cat.limits.map((l) => l.price), ...cat.features.map((f) => f.price))
}

export function guessCurrency(): Currency {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    // India-first: INR unless the visitor is clearly in the UAE or the Americas (payment gateways review in INR).
    if (tz === 'Asia/Dubai') return 'AED'
    if (tz.startsWith('America/')) return 'USD'
    return 'INR'
  } catch {
    return 'INR'
  }
}

/** True when calls are not open yet in this currency's market (India and the UAE at launch). */
export function channelSoon(p: PublicPricing | undefined, ch: 'voice') {
  return !!p?.channels && p.channels[ch] === false
}

/** " in India" when calls are coming soon only in this market, "" when they are coming soon everywhere.
 * @example `coming soon${soonIn(d)}` */
export function soonIn(p: PublicPricing | undefined) {
  return p?.voice_enabled === false ? '' : ` in ${soonWhere(p)}`
}

/** Where calls are coming soon, for copy like "coming soon in India". @example soonWhere({ market: 'AE' }) // "the UAE" */
export function soonWhere(p: Pick<PublicPricing, 'market' | 'currency'> | undefined) {
  const m = p?.market ?? (p?.currency === 'AED' ? 'AE' : p?.currency === 'INR' ? 'IN' : 'US')
  return m === 'AE' ? 'the UAE' : m === 'IN' ? 'India' : 'this market'
}

/** True once the server says AI calls are switched on (VOICE_ENABLED); false while loading or off, so voice copy says "coming soon" until then. */
export function useVoiceLive() {
  return usePublicPricing(guessCurrency()).data?.voice_enabled === true
}

export function usePublicPricing(currency: Currency) {
  return useQuery({
    queryKey: ['public-pricing', currency],
    queryFn: () => http.get<PublicPricing>('/public/pricing', { params: { currency } }).then((r) => r.data),
    staleTime: 5 * 60_000,
  })
}

/** Removes floating-point dust (2.5 * 0.8 = 2.0000000000000004) so whole numbers stay whole. */
export function tidy(v: number) {
  return Math.round(v * 1e6) / 1e6
}

/**
 * Whole amounts without decimals, fractional ones exactly.
 * @example money(4999, 'INR') // "₹4,999"
 * @example money(1.5, 'INR')  // "₹1.50"
 * @example money(0.05, 'INR') // "₹0.05"
 * @example money(0.001, 'USD') // "$0.001"
 * @example money(0.0638, 'USD') // "$0.0638" (per-minute call rates keep 4 decimals below 1)
 */
export function money(v: number, cur: Currency) {
  const n = tidy(v)
  const whole = Number.isInteger(n)
  return new Intl.NumberFormat(LOCALE[cur], {
    style: 'currency',
    currency: cur,
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : n < 1 ? 4 : 3,
  }).format(n)
}

/**
 * Totals in the calculator: rounded to whole units above 100, otherwise to cents/paise.
 * @example moneyTotal(14995.2, 'INR') // "₹14,995"
 * @example moneyTotal(12.345, 'USD')  // "$12.35"
 */
export function moneyTotal(v: number, cur: Currency) {
  const big = Math.abs(v) >= 100
  return new Intl.NumberFormat(LOCALE[cur], {
    style: 'currency',
    currency: cur,
    minimumFractionDigits: big || Number.isInteger(tidy(v)) ? 0 : 2,
    maximumFractionDigits: big ? 0 : 2,
  }).format(v)
}

/** A rate after a plan's usage discount. @example discounted(1.5, 0.2) // 1.2 */
export function discounted(rate: number, discount: number) {
  return tidy(rate * (1 - discount))
}

/**
 * Calls are sold at the carrier's cost + a thin markup, so plan discounts never apply to them
 * (mirrors NO_DISCOUNT_CHANNELS on the server).
 */
export const NO_DISCOUNT_RATES: ReadonlySet<string> = new Set(['voice_ai_minute', 'whatsapp_marketing', 'whatsapp_utility'])

/** The rate a plan pays for one item. @example planRate('voice_ai_minute', 6.6, 0.2) // 6.6 */
export function planRate(key: string, rate: number, discount: number) {
  return NO_DISCOUNT_RATES.has(key) ? tidy(rate) : discounted(rate, discount)
}

export const percent = (fraction: number) => `${Math.round(fraction * 100)}%`

/** A plan limit for display. @example formatLimit(null) // "Unlimited"; formatLimit(10000) // "10,000" */
export function formatLimit(v: number | null | undefined) {
  if (v === null) return 'Unlimited'
  if (v === undefined) return '—'
  return v.toLocaleString('en-IN')
}

export function findPlan(p: PublicPricing | undefined, key: 'starter' | 'pro') {
  return p?.plans.find((x) => x.key === key)
}

// ------------------------------------------------------------------ calculator

export interface Volumes {
  emails: number
  aiMinutes: number
  chatReplies: number
  /** AI Assistant questions and AI agent runs, at typical metered prices. */
  aiQuestions: number
  agentRuns: number
}

/**
 * Monthly usage at list (Starter) rates.
 * @example
 * usageAtListRates({ emails: 10000, aiMinutes: 100, chatReplies: 0 },
 *   { email: 0.05, voice_ai_minute: 6, ... }) // 500 + 600 = 1100
 */
export function usageAtListRates(v: Volumes, rates: Record<RateKey, number>) {
  return tidy(
    v.emails * rates.email +
      v.aiMinutes * rates.voice_ai_minute +
      v.chatReplies * rates.chat_reply +
      (v.aiQuestions ?? 0) * (rates.ai_assistant_message_typical ?? 0) +
      (v.agentRuns ?? 0) * (rates.ai_agent_run_typical ?? 0),
  )
}

/** Monthly spend on AI calls at list rates: never discounted. */
export function callUsage(v: Volumes, rates: Record<RateKey, number>) {
  return tidy(v.aiMinutes * rates.voice_ai_minute)
}

/**
 * What a plan costs for a month: its fee plus usage after its discount; calls are never discounted.
 * @example planMonthlyCost({ price: 4999, usage_discount: 0.2 }, 20000) // 4999 + 16000 = 20999
 * @example planMonthlyCost({ price: 4999, usage_discount: 0.2 }, 20000, 5000) // 4999 + 12000 + 5000
 */
export function planMonthlyCost(plan: Pick<PublicPlan, 'price' | 'usage_discount'>, listUsage: number, undiscounted = 0) {
  return tidy(plan.price + (listUsage - undiscounted) * (1 - plan.usage_discount) + undiscounted)
}

/**
 * Usage (at list rates) where two plans cost the same; null when the pricier plan never catches up.
 * @example breakEvenUsage({ price: 0, usage_discount: 0 }, { price: 4999, usage_discount: 0.2 }) // 24995
 * @example breakEvenUsage({ price: 0, usage_discount: 0 }, { price: 49, usage_discount: 0.2 })   // 245
 */
export function breakEvenUsage(a: Pick<PublicPlan, 'price' | 'usage_discount'>, b: Pick<PublicPlan, 'price' | 'usage_discount'>) {
  const discountGap = b.usage_discount - a.usage_discount
  if (discountGap <= 0) return null
  return tidy((b.price - a.price) / discountGap)
}

export interface PlanComparison {
  listUsage: number
  /** The part of listUsage a plan discount applies to (everything except calls). */
  discountableUsage: number
  starter: number
  pro: number
  cheaper: 'starter' | 'pro' | 'equal'
  /** How much the cheaper plan saves a month. */
  savings: number
  breakEven: number | null
}

/**
 * Starter vs Pro for a month of usage.
 * @example
 * comparePlans(starter, pro, rates, volumes) // { starter: 1100, pro: 3879, cheaper: 'starter', savings: 2779, ... }
 */
export function comparePlans(
  starter: Pick<PublicPlan, 'price' | 'usage_discount'>,
  pro: Pick<PublicPlan, 'price' | 'usage_discount'>,
  rates: Record<RateKey, number>,
  v: Volumes,
): PlanComparison {
  const listUsage = usageAtListRates(v, rates)
  const calls = callUsage(v, rates)
  const s = planMonthlyCost(starter, listUsage, calls)
  const p = planMonthlyCost(pro, listUsage, calls)
  const diff = tidy(s - p)
  return {
    listUsage,
    discountableUsage: tidy(listUsage - calls),
    starter: s,
    pro: p,
    cheaper: Math.abs(diff) < 0.005 ? 'equal' : diff > 0 ? 'pro' : 'starter',
    savings: Math.abs(diff),
    breakEven: breakEvenUsage(starter, pro),
  }
}
