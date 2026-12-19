import { useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ArrowLeft, Check, Minus, Plus, Sparkles, TriangleAlert } from 'lucide-react'
import { billingApi, type BillingScope, bqk, type CustomCatalogue, type CustomItems, type CustomPreview, type PlanOverview } from '@/api/billing'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Badge } from '@/components/ui/misc'
import { cn } from '@/lib/utils'
import { formatMoney } from '@/lib/money'

/** How the builder groups the limits; anything not listed lands in "More". */
const GROUPS: { title: string; keys: string[] }[] = [
  { title: 'Team and CRM', keys: ['members', 'contacts', 'applications', 'pipelines', 'contact_fields', 'quotes_per_month'] },
  { title: 'Lead capture and automation', keys: ['lead_forms', 'lead_sources', 'workflows', 'booking_pages'] },
  { title: 'Chat, calls and AI', keys: ['chatbots', 'chat_seats', 'knowledge_sources', 'voice_agents', 'ai_assistant_messages_per_day', 'ai_agent_runs_per_day'] },
  { title: 'Cold outbound', keys: ['outreach_mailboxes', 'outreach_sequences', 'outreach_emails_per_day', 'prospects_per_month'] },
]

/** "deal pipelines" -> "deal pipeline" when the count is 1. */
const unit = (n: number, label: string) => (n !== 1 || / a (day|month)$/.test(label) ? label : label.replace(/boxes$/, 'box').replace(/s$/, ''))

const formatDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })

export function customPrice(cat: CustomCatalogue, items: CustomItems) {
  const limits = cat.limits.reduce((s, l) => s + (items.limits[l.key] ?? 0) * l.price, 0)
  const features = cat.features.reduce((s, f) => s + (items.features.includes(f.key) ? f.price : 0), 0)
  return Math.round((limits + features) * 100) / 100
}

/** One-line summary of Custom items, e.g. "+2 team members, Lead scoring". */
export function describeCustom(cat: CustomCatalogue, items: CustomItems) {
  const parts = cat.limits
    .filter((l) => items.limits[l.key])
    .map((l) => `+${(items.limits[l.key] * l.step).toLocaleString()} ${unit(items.limits[l.key] * l.step, l.label)}`)
  return [...parts, ...cat.features.filter((f) => items.features.includes(f.key)).map((f) => f.label)]
}

function Stepper({ value, onChange, max, label }: { value: number; onChange: (v: number) => void; max: number; label: string }) {
  return (
    <div className="flex shrink-0 items-center rounded-md border bg-background" role="group" aria-label={label}>
      <button
        type="button"
        className="grid size-8 place-items-center text-muted-foreground transition hover:text-foreground disabled:opacity-40"
        onClick={() => onChange(value - 1)}
        disabled={value <= 0}
        aria-label={`Fewer ${label}`}
      >
        <Minus className="size-3.5" />
      </button>
      <span className="w-7 text-center text-sm font-medium tabular-nums" aria-live="polite">
        {value}
      </span>
      <button
        type="button"
        className="grid size-8 place-items-center text-muted-foreground transition hover:text-foreground disabled:opacity-40"
        onClick={() => onChange(value + 1)}
        disabled={value >= max}
        aria-label={`More ${label}`}
      >
        <Plus className="size-3.5" />
      </button>
    </div>
  )
}

const EMPTY: CustomItems = { limits: {}, features: [] }

export function CustomPlanBuilder({
  orgId,
  plan,
  open,
  onOpenChange,
  onAddCredit,
  gst,
}: {
  orgId: string
  plan: PlanOverview
  open: boolean
  onOpenChange: (o: boolean) => void
  onAddCredit: (() => void) | null
  gst: boolean
}) {
  const cat = plan.custom.catalogue
  const cur = plan.currency
  const start = plan.custom.scheduled_items ?? plan.custom.items ?? EMPTY
  const [items, setItems] = useState<CustomItems>(start)
  const [review, setReview] = useState<CustomPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const summaryRef = useRef<HTMLElement>(null)
  const qc = useQueryClient()
  const scope: BillingScope = { kind: 'org', id: orgId }

  const price = useMemo(() => customPrice(cat, items), [cat, items])
  const picked = describeCustom(cat, items)
  const pct = Math.min(100, Math.round((price / cat.pro_price) * 100))
  const proBetter = price >= cat.pro_price
  const proClose = !proBetter && price >= cat.pro_price * 0.75
  const unchanged = JSON.stringify(normalise(items)) === JSON.stringify(normalise(plan.custom.items ?? EMPTY)) && !plan.custom.scheduled_items && plan.plan === 'custom' && plan.status === 'active'
  const tax = cur === 'INR' && gst ? ' + GST' : ''

  const setPacks = (key: string, n: number) => {
    setReview(null)
    setItems((s) => ({ ...s, limits: { ...s.limits, [key]: n } }))
  }
  const toggle = (key: string) => {
    setReview(null)
    setItems((s) => ({ ...s, features: s.features.includes(key) ? s.features.filter((f) => f !== key) : [...s.features, key] }))
  }
  const close = (o: boolean) => {
    onOpenChange(o)
    if (!o) {
      setReview(null)
      setItems(start)
    }
  }
  const doReview = async () => {
    setBusy(true)
    try {
      setReview(await billingApi.previewCustom(scope, normalise(items)))
      // On small screens the summary sits below the choices: bring the review into view.
      if (window.matchMedia('(max-width: 1023px)').matches) requestAnimationFrame(() => summaryRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }))
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const confirm = async () => {
    if (!review) return
    setBusy(true)
    try {
      await billingApi.setCustom(scope, normalise(items), review.charge_now)
      await qc.invalidateQueries({ queryKey: bqk.all })
      toast.success(DONE[review.action] ?? 'Custom plan saved')
      close(false)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const actions = (
    <>
      {!review ? (
        <Button className="w-full" onClick={doReview} loading={busy} disabled={price <= 0 || proBetter || unchanged} data-testid="custom-review">
          Review plan
        </Button>
      ) : (
        <>
          <Button variant="outline" onClick={() => setReview(null)} disabled={busy}>
            <ArrowLeft /> Back
          </Button>
          {review.enough ? (
            <Button className="flex-1" onClick={confirm} loading={busy} data-testid="custom-confirm">
              {review.charge_now > 0 ? `Pay ${formatMoney(review.charge_now, cur)}` : review.action === 'schedule' ? 'Schedule change' : 'Confirm'}
            </Button>
          ) : (
            onAddCredit && (
              <Button
                className="flex-1"
                onClick={() => {
                  close(false)
                  onAddCredit()
                }}
              >
                <Plus /> Add credit
              </Button>
            )
          )}
        </>
      )}
    </>
  )

  const byKey = new Map(cat.limits.map((l) => [l.key, l]))
  const listed = new Set(GROUPS.flatMap((g) => g.keys))
  const groups = [...GROUPS, { title: 'More', keys: cat.limits.map((l) => l.key).filter((k) => !listed.has(k)) }]
    .map((g) => ({ ...g, rows: g.keys.map((k) => byKey.get(k)).filter((l) => l !== undefined) }))
    .filter((g) => g.rows.length > 0)

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="flex max-h-[92vh] w-[calc(100vw-1.5rem)] max-w-5xl flex-col gap-0 overflow-hidden p-0" data-testid="custom-builder">
        <DialogHeader className="border-b px-5 py-4 text-left">
          <DialogTitle>{plan.plan === 'custom' ? 'Change your Custom plan' : 'Build a Custom plan'}</DialogTitle>
          <DialogDescription>Start from Starter and add only what you need. The monthly price is charged from your wallet; usage stays at standard rates.</DialogDescription>
        </DialogHeader>
        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[1fr_320px] lg:overflow-hidden">
          {/* Choices */}
          <div className="min-w-0 space-y-6 px-5 py-5 lg:overflow-y-auto">
            {groups.map((g) => (
              <section key={g.title}>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{g.title}</h3>
                <div className="divide-y rounded-lg border">
                  {g.rows.map((l) => {
                    const n = items.limits[l.key] ?? 0
                    return (
                      <div key={l.key} className={cn('flex items-center gap-3 px-3 py-2.5', n > 0 && 'bg-primary/5')} data-testid={`custom-limit-${l.key}`}>
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium first-letter:uppercase">
                            {(l.base + n * l.step).toLocaleString()} {unit(l.base + n * l.step, l.label)}
                          </div>
                          <div className="text-xs text-muted-foreground">
                            Starter has {l.base.toLocaleString()} · +{l.step.toLocaleString()} for {formatMoney(l.price, cur)}/mo
                          </div>
                        </div>
                        <div className="hidden w-20 text-right text-sm tabular-nums text-muted-foreground sm:block">{n > 0 ? `+${formatMoney(n * l.price, cur)}` : ''}</div>
                        <Stepper value={n} max={l.max_packs} onChange={(v) => setPacks(l.key, v)} label={l.label} />
                      </div>
                    )
                  })}
                </div>
              </section>
            ))}
            <section>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Pro features</h3>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {cat.features.map((f) => {
                  const on = items.features.includes(f.key)
                  return (
                    <button
                      key={f.key}
                      type="button"
                      role="checkbox"
                      aria-checked={on}
                      onClick={() => toggle(f.key)}
                      className={cn(
                        'flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-left text-sm transition hover:border-primary/50',
                        on && 'border-primary bg-primary/5 ring-1 ring-primary/30',
                      )}
                      data-testid={`custom-feature-${f.key}`}
                    >
                      <span className={cn('mt-0.5 grid size-4 shrink-0 place-items-center rounded border', on ? 'border-primary bg-primary text-primary-foreground' : 'bg-background')}>
                        {on && <Check className="size-3" />}
                      </span>
                      <span className="min-w-0 flex-1">{f.label}</span>
                      <span className="shrink-0 tabular-nums text-muted-foreground">{formatMoney(f.price, cur)}</span>
                    </button>
                  )
                })}
              </div>
            </section>
          </div>

          {/* Summary */}
          <aside ref={summaryRef} className="flex min-w-0 scroll-mt-2 flex-col border-t bg-muted/30 lg:border-l lg:border-t-0">
            <div className="flex-1 space-y-4 px-5 py-5 lg:overflow-y-auto">
              {!review ? (
                <>
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Your plan</div>
                    <div className="mt-1 flex items-baseline gap-1" data-testid="custom-total">
                      <span className="text-3xl font-semibold tabular-nums">{formatMoney(price, cur)}</span>
                      <span className="text-sm text-muted-foreground">/month{tax}</span>
                    </div>
                  </div>
                  {picked.length ? (
                    <ul className="space-y-1.5 text-sm">
                      <li className="flex gap-2 text-muted-foreground">
                        <Check className="mt-0.5 size-4 shrink-0" /> Everything in Starter
                      </li>
                      {picked.map((x) => (
                        <li key={x} className="flex gap-2">
                          <Check className="mt-0.5 size-4 shrink-0 text-success-strong" />
                          <span className="min-w-0 first-letter:uppercase">{x}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted-foreground">Add team members, contacts, workflows or Pro features to build your plan.</p>
                  )}
                  <div>
                    <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                      <span>Compared with Pro</span>
                      <span className="tabular-nums">{formatMoney(cat.pro_price, cur)}</span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                      <div className={cn('h-full rounded-full transition-all', proBetter ? 'bg-destructive' : proClose ? 'bg-warning' : 'bg-primary')} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                  {(proBetter || proClose) && (
                    <div className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="custom-pro-hint">
                      <Sparkles className="mr-1 inline size-3.5" />
                      {proBetter
                        ? `Pro costs less (${formatMoney(cat.pro_price, cur)}) and includes all of this, plus 20% off usage. Choose Pro instead.`
                        : `For ${formatMoney(cat.pro_price - price, cur)} more, Pro includes everything here, higher limits and 20% off usage.`}
                    </div>
                  )}
                </>
              ) : (
                <ReviewPanel review={review} cur={cur} tax={tax} periodEnd={plan.current_period_end} />
              )}
            </div>
            <div className="hidden gap-2 border-t bg-card px-5 py-3 lg:flex">
              {actions}
            </div>
          </aside>
        </div>
        {/* Small screens: the total and the next step stay visible while choosing. */}
        <div className="flex items-center gap-3 border-t bg-card px-4 py-3 lg:hidden" data-testid="custom-mobile-bar">
          {!review && (
            <div className="min-w-0 flex-1">
              <div className="text-base font-semibold tabular-nums">{formatMoney(price, cur)}</div>
              <div className="text-xs text-muted-foreground">per month{tax}</div>
            </div>
          )}
          <div className={cn('flex gap-2', review ? 'w-full' : 'shrink-0')}>{actions}</div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

const DONE: Record<string, string> = {
  start: 'Your Custom plan is active',
  upgrade: 'Custom plan upgraded',
  apply: 'Custom plan updated',
  keep: 'You keep your Custom plan',
  schedule: 'Change scheduled for the end of this period',
}

function ReviewPanel({ review, cur, tax, periodEnd }: { review: CustomPreview; cur: string; tax: string; periodEnd: string | null }) {
  const when = review.effective_at ? formatDate(review.effective_at) : null
  const end = periodEnd ? formatDate(periodEnd) : 'the end of this period'
  const what: Record<string, string> = {
    start: `Charged now for one month from ${when ?? 'today'}, then renews monthly from your wallet.`,
    upgrade: `Your new limits apply now. You pay the difference for the rest of this period (until ${end}); after that it renews at the new price.`,
    apply: `Applies now at no extra charge: you already paid more this period. It renews at the new price on ${end}.`,
    keep: 'Cancels the scheduled change. Your plan stays as it is.',
    schedule: `Nothing is charged now. You keep your current plan until ${when ?? end}, then this plan starts and renews monthly.`,
    none: 'This is already your plan.',
  }
  return (
    <div className="space-y-4" data-testid="custom-review-panel">
      <div className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Review</div>
      <dl className="space-y-2 text-sm">
        <div className="flex justify-between gap-3">
          <dt className="text-muted-foreground">Monthly price</dt>
          <dd className="font-medium tabular-nums">
            {formatMoney(review.price, cur)}
            {tax}
          </dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-muted-foreground">Charged now</dt>
          <dd className="font-semibold tabular-nums" data-testid="custom-charge-now">
            {formatMoney(review.charge_now, cur)}
          </dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt className="text-muted-foreground">Available in wallet</dt>
          <dd className={cn('tabular-nums', !review.enough && 'font-medium text-danger-strong')}>{formatMoney(review.available, cur)}</dd>
        </div>
      </dl>
      <p className="text-sm text-muted-foreground">{what[review.action]}</p>
      {review.action === 'schedule' && (
        <Badge variant="outline" className="font-normal">
          Starts {when ?? end}
        </Badge>
      )}
      {!review.enough && (
        <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">Your available balance is too low. Add credit first.</p>
      )}
      {review.over_limits.length > 0 && (
        <div className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="custom-over-limits">
          <div className="flex items-center gap-1.5 font-medium">
            <TriangleAlert className="size-3.5" /> You already use more than this plan allows
          </div>
          <ul className="mt-1 list-disc pl-5">
            {review.over_limits.map((o) => (
              <li key={o.key}>
                {o.used.toLocaleString()} {o.label} (plan allows {o.limit.toLocaleString()})
              </li>
            ))}
          </ul>
          <p className="mt-1">Nothing is deleted, but you can't add more until you're under the limit.</p>
        </div>
      )}
    </div>
  )
}

function normalise(items: CustomItems): CustomItems {
  return {
    limits: Object.fromEntries(Object.entries(items.limits).filter(([, n]) => n > 0).sort(([a], [b]) => a.localeCompare(b))),
    features: [...items.features].sort(),
  }
}
