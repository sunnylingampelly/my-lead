import { Fragment, type ReactNode } from 'react'
import { Check, Minus } from 'lucide-react'
import { cn } from '@/lib/utils'
import { customFrom, findPlan, formatLimit, money, percent, type Currency, type LimitKey, type PublicPricing } from '../pricing'

const LIMITS: { key: LimitKey; label: string }[] = [
  { key: 'applications', label: 'Applications (brands)' },
  { key: 'members', label: 'Team members' },
  { key: 'contacts', label: 'Contacts' },
  { key: 'lead_forms', label: 'Lead forms' },
  { key: 'lead_sources', label: 'Lead sources (JustDial, IndiaMART, 99acres, Google Ads…)' },
  { key: 'pipelines', label: 'Deal pipelines' },
  { key: 'workflows', label: 'Automation workflows' },
  { key: 'booking_pages', label: 'Booking pages' },
  { key: 'contact_fields', label: 'Custom contact fields' },
  { key: 'chatbots', label: 'Website chatbots' },
  { key: 'knowledge_sources', label: 'Chatbot knowledge sources' },
  { key: 'chat_seats', label: 'Live-chat agents' },
  { key: 'voice_agents', label: 'AI calling agents' },
]

/** AI Team features: pay per use on both plans, with a daily fair-use limit. */
const AI_FEATURES: { key: LimitKey; label: string }[] = [
  { key: 'ai_assistant_messages_per_day', label: 'AI Assistant' },
  { key: 'ai_agent_runs_per_day', label: 'AI agents (runs)' },
]

const BOTH = [
  'Email campaigns, one-off emails and Write with AI',
  'Lead sources: webhooks for JustDial, 99acres, MagicBricks, Housing.com, Google Ads, Zapier and Make; IndiaMART push and pull',
  'Form auto-reply, consent checkboxes and DPDP consent records',
  'A “Manage my data” page for your contacts',
  'AI chatbot in Hindi, Hinglish, 8 more Indian languages or auto, with a monthly spend cap',
  'Unified inbox for chats and email replies; follow-ups stop on reply',
  'Booking pages with reminders, cancel and reschedule',
  'CRM: deal fields, contact merge, tasks and a touch-friendly deals board',
  'Email alerts, push notifications and an installable app',
  'Analytics for every channel, with lead-source attribution',
  'Simulation mode before going live',
  'TCPA, TRAI and UAE TDRA rules, consent and opt-out tools',
  'Two-factor sign-in',
]

const yes = (
  <>
    <Check className="size-4 text-primary" aria-hidden />
    <span className="sr-only">Included</span>
  </>
)

const no = (
  <>
    <Minus className="size-4 text-muted-foreground" aria-hidden />
    <span className="sr-only">Not included</span>
  </>
)

/** Starter, Pro and Custom, every number and Pro feature from the API. Column headers stick below the site header. */
export function Comparison({ data, currency }: { data: PublicPricing | undefined; currency: Currency }) {
  const starter = findPlan(data, 'starter')
  const pro = findPlan(data, 'pro')
  const branded = (p: typeof pro) => !p?.features.some((f) => /no lead orbit branding/i.test(f))
  const gst = currency === 'INR' && data?.gst_rate ? ' + GST' : ''
  const wait = <span className="inline-block h-4 w-16 animate-pulse rounded bg-muted" />
  const cat = data?.custom
  const from = customFrom(cat)
  /** A Custom cell: what Starter gives, plus what one more pack costs. */
  const addOn = (main: ReactNode, key: string) => {
    const l = cat?.limits.find((x) => x.key === key)
    if (!starter) return wait
    if (!l) return main
    return (
      <span className="flex flex-col">
        <span>{main}</span>
        <span className="text-xs font-normal text-primary">
          +{l.step.toLocaleString('en-IN')} for {money(l.price, currency)}
        </span>
      </span>
    )
  }
  const featurePrice = (key: string) => {
    const f = cat?.features.find((x) => x.key === key)
    if (!data) return wait
    return f ? <span className="text-xs font-medium text-primary sm:text-sm">{money(f.price, currency)}/mo</span> : no
  }

  const groups: { title: string; rows: { label: string; s: ReactNode; p: ReactNode; c: ReactNode }[] }[] = [
    {
      title: 'Price',
      rows: [
        {
          label: 'Monthly fee',
          s: starter ? `${money(starter.price, currency)}` : wait,
          p: pro ? `${money(pro.price, currency)}${pro.price > 0 ? gst : ''}` : wait,
          c: from !== undefined ? `From ${money(from, currency)}/item` : wait,
        },
        {
          label: 'Discount on usage (calls excluded)',
          s: starter ? (starter.usage_discount > 0 ? percent(starter.usage_discount) : <Minus className="size-4 text-muted-foreground" aria-label="None" />) : wait,
          p: pro ? percent(pro.usage_discount) : wait,
          c: data ? <Minus className="size-4 text-muted-foreground" aria-label="None" /> : wait,
        },
      ],
    },
    {
      title: 'Limits',
      rows: LIMITS.map((l) => ({
        // "(coming soon)" while AI calls are switched off (VOICE_ENABLED)
        label: l.key === 'voice_agents' && data?.voice_enabled !== true ? `${l.label} (coming soon)` : l.label,
        s: starter ? formatLimit(starter.limits[l.key]) : wait,
        p: pro ? formatLimit(pro.limits[l.key]) : wait,
        c: addOn(starter ? formatLimit(starter.limits[l.key]) : '', l.key),
      })),
    },
    {
      title: 'AI Team',
      rows: AI_FEATURES.map((l) => {
        const cell = (p: typeof pro) =>
          p ? (
            <span className="flex flex-col">
              <span>Pay per use</span>
              <span className="text-xs text-muted-foreground">Fair-use limit: {formatLimit(p.limits[l.key])}/day</span>
            </span>
          ) : (
            wait
          )
        return { label: l.label, s: cell(starter), p: cell(pro), c: addOn(cell(starter), l.key) }
      }),
    },
    {
      title: 'Branding',
      rows: [
        {
          label: 'Lead Orbit branding on forms',
          s: starter ? (branded(starter) ? 'Shown' : 'Removed') : wait,
          p: pro ? (branded(pro) ? 'Shown' : 'Removed') : wait,
          c: starter ? (
            <span className="flex flex-col">
              <span>Shown</span>
              {cat?.features.some((f) => f.key === 'remove_branding') && <span className="text-xs font-normal text-primary">Remove for {money(cat.features.find((f) => f.key === 'remove_branding')!.price, currency)}/mo</span>}
            </span>
          ) : (
            wait
          ),
        },
      ],
    },
    ...(data?.pro_features?.length
      ? [
          {
            title: 'Pro features',
            rows: data.pro_features.map((f) => {
              const cell = (p: typeof pro) => (!p ? wait : p.includes?.includes(f.key) ? yes : no)
              return { label: f.label, s: cell(starter), p: cell(pro), c: starter?.includes?.includes(f.key) ? yes : featurePrice(f.key) }
            }),
          },
        ]
      : []),
    { title: 'Included on every plan', rows: BOTH.map((label) => ({ label, s: yes, p: yes, c: yes })) },
  ]

  return (
    <div className="rounded-[1.75rem] border bg-card shadow-card" data-testid="comparison-table">
      <table className="w-full table-fixed border-separate border-spacing-0 text-sm">
        <caption className="sr-only">Starter, Pro and Custom compared</caption>
        <colgroup>
          <col className="w-[37%] sm:w-[40%]" />
          <col />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr>
            <th scope="col" className="sticky top-16 z-10 rounded-tl-[1.75rem] border-b bg-card/95 px-4 py-5 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground backdrop-blur sm:px-8">
              Compare plans
            </th>
            {[starter, pro].map((p, i) => (
              <th key={i} scope="col" className="sticky top-16 z-10 border-b bg-card/95 px-2 py-5 text-left backdrop-blur sm:px-6">
                <span className={cn('block text-base font-semibold', i === 1 && 'text-primary')}>{p?.name ?? (i ? 'Pro' : 'Starter')}</span>
                <span className="block text-xs font-normal tabular-nums text-muted-foreground">
                  {p ? `${money(p.price, currency)}/mo${p.price > 0 ? gst : ''}` : '…'}
                </span>
              </th>
            ))}
            <th scope="col" className="sticky top-16 z-10 rounded-tr-[1.75rem] border-b bg-card/95 px-2 py-5 text-left backdrop-blur sm:px-6">
              <span className="block text-base font-semibold">Custom</span>
              <span className="block text-xs font-normal tabular-nums text-muted-foreground">{from !== undefined ? `From ${money(from, currency)}/item` : '…'}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <Fragment key={g.title}>
              <tr>
                <th colSpan={4} scope="colgroup" className="bg-muted/50 px-4 py-2.5 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground sm:px-8">
                  {g.title}
                </th>
              </tr>
              {g.rows.map((r) => (
                <tr key={r.label} className="transition-colors hover:bg-muted/30">
                  <th scope="row" className="break-words border-b px-4 py-3.5 text-left font-normal text-foreground sm:px-8">
                    {r.label}
                  </th>
                  <td className="border-b px-2 py-3.5 tabular-nums sm:px-6">
                    <span className="flex items-center">{r.s}</span>
                  </td>
                  <td className="border-b bg-primary/[0.03] px-2 py-3.5 font-medium tabular-nums sm:px-6">
                    <span className="flex items-center">{r.p}</span>
                  </td>
                  <td className="border-b px-2 py-3.5 tabular-nums sm:px-6">
                    <span className="flex items-center">{r.c}</span>
                  </td>
                </tr>
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  )
}
