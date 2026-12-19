/**
 * The public Custom plan builder on /pricing: start from Starter, add packs and single Pro features, and see the
 * monthly price live. Prices come from GET /public/pricing ("custom"); the same catalogue the app bills with.
 * Visitors sign up free and activate the plan from Billing in their workspace.
 */
import { useMemo, useState } from 'react'
import { Check, Minus, Plus, RotateCcw, Sparkles } from 'lucide-react'
import { cn } from '@/lib/utils'
import { AnimatedNumber } from '../components/AnimatedNumber'
import { CtaLink } from '../components/Buttons'
import { customTotal, money, moneyTotal, type Currency, type CustomLimit, type CustomPick, type PublicPricing } from '../pricing'
import { appHref } from '@/lib/hosts'

const GROUPS: { title: string; keys: string[] }[] = [
  { title: 'Team and CRM', keys: ['members', 'contacts', 'applications', 'pipelines', 'contact_fields', 'quotes_per_month'] },
  { title: 'Lead capture and automation', keys: ['lead_forms', 'lead_sources', 'workflows', 'booking_pages'] },
  { title: 'Chat, calls and AI', keys: ['chatbots', 'chat_seats', 'knowledge_sources', 'voice_agents', 'ai_assistant_messages_per_day', 'ai_agent_runs_per_day'] },
  { title: 'Cold outbound', keys: ['outreach_mailboxes', 'outreach_sequences', 'outreach_emails_per_day', 'prospects_per_month'] },
]

/** One-click starting points; every key exists in the catalogue (unknown ones are ignored). */
const PRESETS: { name: string; hint: string; pick: CustomPick }[] = [
  { name: 'Growing team', hint: 'More people and contacts', pick: { limits: { members: 3, contacts: 2 }, features: [] } },
  { name: 'Automated follow-up', hint: 'Workflows, scoring, routing', pick: { limits: { workflows: 5 }, features: ['lead_scoring', 'assignment_rules'] } },
  { name: 'Website sales', hint: 'Chatbot, live chat, your brand', pick: { limits: { chatbots: 1, chat_seats: 2, knowledge_sources: 2 }, features: ['remove_branding'] } },
  { name: 'Cold outbound', hint: 'Mailboxes, volume, prospects', pick: { limits: { outreach_mailboxes: 2, outreach_emails_per_day: 4, prospects_per_month: 2 }, features: [] } },
]

const EMPTY: CustomPick = { limits: {}, features: [] }
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
/** "deal pipelines" -> "deal pipeline" when the count is 1. */
const unit = (n: number, label: string) => (n !== 1 || / a (day|month)$/.test(label) ? label : label.replace(/boxes$/, 'box').replace(/s$/, ''))

function Stepper({ value, max, label, onChange }: { value: number; max: number; label: string; onChange: (v: number) => void }) {
  const btn = 'grid size-9 place-items-center rounded-full text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-35'
  return (
    <div className="flex shrink-0 items-center gap-0.5 rounded-full border bg-background p-0.5" role="group" aria-label={cap(label)}>
      <button type="button" className={btn} onClick={() => onChange(value - 1)} disabled={value <= 0} aria-label={`Fewer ${label}`}>
        <Minus className="size-3.5" aria-hidden />
      </button>
      <span className="w-6 text-center text-sm font-semibold tabular-nums" aria-live="polite">
        {value}
      </span>
      <button type="button" className={btn} onClick={() => onChange(value + 1)} disabled={value >= max} aria-label={`More ${label}`}>
        <Plus className="size-3.5" aria-hidden />
      </button>
    </div>
  )
}

function LimitRow({ l, packs, currency, onChange }: { l: CustomLimit; packs: number; currency: Currency; onChange: (v: number) => void }) {
  const total = l.base + packs * l.step
  return (
    <div className={cn('flex items-center gap-3 rounded-2xl border bg-card px-4 py-3 transition-colors', packs > 0 && 'border-primary/40 bg-primary/[0.04]')} data-testid={`mk-custom-${l.key}`}>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium">
          <span className="tabular-nums">{total.toLocaleString('en-IN')}</span> {unit(total, l.label)}
        </div>
        <div className="text-xs text-muted-foreground">
          {packs > 0 ? (
            <span className="font-medium text-primary">+{money(packs * l.price, currency)}/mo</span>
          ) : (
            <>
              Starter has {l.base.toLocaleString('en-IN')} · +{l.step.toLocaleString('en-IN')} for {money(l.price, currency)}
            </>
          )}
        </div>
      </div>
      <Stepper value={packs} max={l.max_packs} label={l.label} onChange={onChange} />
    </div>
  )
}

export function CustomBuilder({ data, currency }: { data: PublicPricing | undefined; currency: Currency }) {
  const cat = data?.custom
  const [pick, setPick] = useState<CustomPick>(PRESETS[1].pick)
  const [preset, setPreset] = useState<string | null>(PRESETS[1].name)
  const total = useMemo(() => (cat ? customTotal(cat, pick) : 0), [cat, pick])
  const gst = currency === 'INR' && !!data?.gst_rate

  if (!cat) return <div className="h-[560px] animate-pulse rounded-[1.75rem] border bg-muted/60" aria-hidden />

  const byKey = new Map(cat.limits.map((l) => [l.key, l]))
  const listed = new Set(GROUPS.flatMap((g) => g.keys))
  const groups = [...GROUPS, { title: 'More', keys: cat.limits.map((l) => l.key).filter((k) => !listed.has(k)) }]
    .map((g) => ({ title: g.title, rows: g.keys.map((k) => byKey.get(k)).filter((l): l is CustomLimit => !!l) }))
    .filter((g) => g.rows.length > 0)
  const chosen = [
    ...cat.limits.filter((l) => pick.limits[l.key]).map((l) => ({ label: `+${(pick.limits[l.key] * l.step).toLocaleString('en-IN')} ${unit(pick.limits[l.key] * l.step, l.label)}`, price: pick.limits[l.key] * l.price })),
    ...cat.features.filter((f) => pick.features.includes(f.key)).map((f) => ({ label: f.label, price: f.price })),
  ]
  const pct = Math.min(100, (total / cat.pro_price) * 100)
  const proBetter = total >= cat.pro_price
  const proClose = !proBetter && total >= cat.pro_price * 0.75
  const per = `/month${gst ? ' + GST' : ''}`

  const setPacks = (key: string, n: number) => {
    setPreset(null)
    setPick((p) => ({ ...p, limits: { ...p.limits, [key]: n } }))
  }
  const toggle = (key: string) => {
    setPreset(null)
    setPick((p) => ({ ...p, features: p.features.includes(key) ? p.features.filter((f) => f !== key) : [...p.features, key] }))
  }
  const applyPreset = (name: string) => {
    const p = PRESETS.find((x) => x.name === name)!
    setPreset(name)
    setPick({
      limits: Object.fromEntries(Object.entries(p.pick.limits).filter(([k]) => byKey.has(k))),
      features: p.pick.features.filter((k) => cat.features.some((f) => f.key === k)),
    })
  }

  return (
    <div data-testid="custom-builder-public">
      {/* Starting points */}
      <div className="mb-8 flex flex-wrap items-center justify-center gap-2" role="group" aria-label="Starting points">
        {PRESETS.map((p) => (
          <button
            key={p.name}
            type="button"
            onClick={() => applyPreset(p.name)}
            aria-pressed={preset === p.name}
            className={cn(
              'rounded-full border bg-card px-4 py-2 text-left text-sm shadow-sm transition hover:border-primary/50',
              preset === p.name && 'border-primary bg-primary text-primary-foreground hover:border-primary',
            )}
          >
            <span className="font-semibold">{p.name}</span>
            <span className={cn('ml-1.5 hidden sm:inline', preset === p.name ? 'text-primary-foreground/80' : 'text-muted-foreground')}>· {p.hint}</span>
          </button>
        ))}
        <button
          type="button"
          onClick={() => {
            setPreset(null)
            setPick(EMPTY)
          }}
          className="inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-sm text-muted-foreground transition hover:text-foreground"
        >
          <RotateCcw className="size-3.5" aria-hidden /> Start from Starter
        </button>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[1fr_380px]">
        {/* Choices */}
        <div className="min-w-0 space-y-8">
          {groups.map((g) => (
            <section key={g.title} aria-label={g.title}>
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">{g.title}</h3>
              <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
                {g.rows.map((l) => (
                  <LimitRow key={l.key} l={l} packs={pick.limits[l.key] ?? 0} currency={currency} onChange={(v) => setPacks(l.key, v)} />
                ))}
              </div>
            </section>
          ))}
          <section aria-label="Pro features">
            <h3 className="mb-3 text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">Pro features, one at a time</h3>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {cat.features.map((f) => {
                const on = pick.features.includes(f.key)
                return (
                  <button
                    key={f.key}
                    type="button"
                    role="checkbox"
                    aria-checked={on}
                    onClick={() => toggle(f.key)}
                    className={cn(
                      'flex items-center gap-3 rounded-2xl border bg-card px-4 py-3 text-left text-sm transition hover:border-primary/50',
                      on && 'border-primary/40 bg-primary/[0.04]',
                    )}
                    data-testid={`mk-custom-feature-${f.key}`}
                  >
                    <span className={cn('grid size-5 shrink-0 place-items-center rounded-md border transition', on ? 'border-primary bg-primary text-primary-foreground' : 'bg-background')}>
                      {on && <Check className="size-3.5" aria-hidden />}
                    </span>
                    <span className="min-w-0 flex-1 font-medium">{f.label}</span>
                    <span className="shrink-0 tabular-nums text-muted-foreground">{money(f.price, currency)}</span>
                  </button>
                )
              })}
            </div>
          </section>
        </div>

        {/* Summary */}
        <aside className="lg:sticky lg:top-24 lg:self-start" id="custom-summary" aria-label="Your Custom plan">
          <div className="mk-ink relative overflow-hidden rounded-[1.75rem] p-7 text-white shadow-card">
            <div className="text-xs font-semibold uppercase tracking-[0.16em] text-indigo-200/80">Your Custom plan</div>
            <div className="mt-3 flex flex-wrap items-baseline gap-x-1.5">
              <AnimatedNumber value={total} format={(n) => moneyTotal(n, currency)} className="text-5xl font-semibold tracking-[-0.03em] tabular-nums" testId="mk-custom-total" />
              <span className="text-sm text-white/60">{per}</span>
            </div>
            <p className="mt-1 text-sm text-white/60">Usage at standard rates, from the same wallet.</p>

            <ul className="mt-6 space-y-2.5 text-sm">
              <li className="flex gap-2.5 text-white/60">
                <Check className="mt-0.5 size-4 shrink-0" aria-hidden /> Everything in Starter
              </li>
              {chosen.map((c) => (
                <li key={c.label} className="flex gap-2.5">
                  <Check className="mt-0.5 size-4 shrink-0 text-indigo-300" aria-hidden />
                  <span className="min-w-0 flex-1">{cap(c.label)}</span>
                  <span className="shrink-0 tabular-nums text-white/60">{money(c.price, currency)}</span>
                </li>
              ))}
              {chosen.length === 0 && <li className="text-white/60">Add team members, contacts, workflows or a Pro feature to build your plan.</li>}
            </ul>

            <div className="mt-6">
              <div className="mb-1.5 flex justify-between text-xs text-white/60">
                <span>Compared with Pro</span>
                <span className="tabular-nums">
                  {money(cat.pro_price, currency)}
                  {per}
                </span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-white/10">
                <div
                  className={cn('h-full rounded-full transition-all duration-500', proBetter ? 'bg-rose-400' : proClose ? 'bg-amber-300' : 'bg-gradient-to-r from-indigo-400 to-violet-400')}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>

            {(proBetter || proClose) && (
              <p className="mt-4 rounded-2xl border border-amber-300/30 bg-amber-300/10 px-4 py-3 text-sm text-amber-100" data-testid="mk-custom-pro-hint">
                <Sparkles className="mr-1.5 inline size-4 -translate-y-px" aria-hidden />
                {proBetter
                  ? `Pro costs less (${money(cat.pro_price, currency)}) and includes all of this, plus 20% off usage. Pro is the better deal.`
                  : `For ${moneyTotal(cat.pro_price - total, currency)} more, Pro includes everything here with higher limits and 20% off usage.`}
              </p>
            )}

            <CtaLink to={appHref('/register')} variant="white" className="mt-7 w-full" arrow>
              Start free, then activate it
            </CtaLink>
            <p className="mt-3 text-center text-xs text-white/50">Activate from Billing in your workspace. Charged monthly from your wallet; change it any time.</p>
          </div>
        </aside>
      </div>

      {/* Phones: the total stays in view while choosing. */}
      <div className="sticky bottom-3 z-20 mt-8 lg:hidden">
        <a
          href="#custom-summary"
          className="mk-ink flex items-center justify-between gap-3 rounded-full px-5 py-3 text-white shadow-lg shadow-indigo-950/30"
          data-testid="mk-custom-bar"
        >
          <span className="text-sm text-white/70">Your plan</span>
          <span className="font-semibold tabular-nums">
            {moneyTotal(total, currency)}
            <span className="text-xs font-normal text-white/60">{per}</span>
          </span>
        </a>
      </div>
    </div>
  )
}
