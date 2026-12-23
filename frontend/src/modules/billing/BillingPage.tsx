import { type ReactNode, useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { Building2, CalendarClock, Check, CheckCircle2, CreditCard, Download, FlaskConical, Gift, Loader2, Lock, Plus, SlidersHorizontal, Sparkles, TrendingDown, TriangleAlert, Undo2, Wallet } from 'lucide-react'
import { billingApi, type BillingScope, bqk, type PlanKey, useBilling, useBillingProfile, usePlan, useTransactions } from '@/api/billing'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BillingDetailsCard, GstBreakdown, InvoicesCard, StatementsCard } from './TaxDocuments'
import { AutopayCard } from './AutopayCard'
import { CustomPlanBuilder, describeCustom } from './CustomPlanBuilder'
import { AgencyPlanDialog } from './AgencyPlanDialog'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Pagination, StatCard } from '@/components/audience'
import { useWorkspace } from '@/hooks/useWorkspace'
import { downloadFile } from '@/lib/download'
import { cn, formatDateTime } from '@/lib/utils'
import { formatMoney } from '@/lib/money'
import { CountryFlag } from '@/components/CountryFlag'
import { countryName } from '@/lib/regions'

const TYPE_LABEL: Record<string, string> = {
  trial_credit: 'Trial credit',
  test_credit: 'Test credit',
  referral_credit: 'Referral credit',
  credit: 'Credit',
  usage: 'Usage',
  adjustment: 'Adjustment',
  refund: 'Refund',
  subscription: 'Plan',
  recurring: 'Recurring',
}
const DEBIT_TYPES = new Set(['usage', 'subscription', 'recurring'])
const LIMIT_LABEL: Record<string, string> = {
  applications: 'Applications',
  members: 'Team members',
  contacts: 'Contacts',
  voice_agents: 'AI calling agents',
  lead_forms: 'Lead forms',
  lead_sources: 'Lead sources',
  booking_pages: 'Booking pages',
  chatbots: 'Website chatbots',
  chat_seats: 'Live-chat agents',
  ai_assistant_messages_per_day: 'AI Assistant messages today',
  ai_agent_runs_per_day: 'AI agent runs today',
  workflows: 'Automation workflows',
  knowledge_sources: 'Chatbot knowledge sources',
  contact_fields: 'Custom contact fields',
  quotes_per_month: 'Quotes this month',
  pipelines: 'Deal pipelines',
  client_logins: 'Client logins',
}
const formatDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })

function UsageMeter({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0
  const full = limit !== null && used >= limit
  return (
    <div className="min-w-0" data-testid={`meter-${label}`}>
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="truncate">{label}</span>
        <span className={cn('shrink-0 tabular-nums text-xs', full ? 'font-medium text-danger-strong' : 'text-muted-foreground')}>
          {used.toLocaleString()} / {limit === null ? 'Unlimited' : limit.toLocaleString()}
        </span>
      </div>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
        <div className={cn('h-full rounded-full', full ? 'bg-destructive' : pct >= 80 ? 'bg-warning' : 'bg-primary')} style={{ width: limit === null ? '0%' : `${pct}%` }} />
      </div>
    </div>
  )
}

/** One plan in the Billing comparison: name, price, then the action (so buttons line up), then what's included. */
function PlanTile({ testId, name, tagline, current, dashed, price, action, note, features }: {
  testId: string
  name: string
  tagline: string
  current: boolean
  dashed?: boolean
  price: ReactNode
  action: ReactNode
  note?: ReactNode
  features: string[]
}) {
  return (
    <div className={cn('flex min-w-0 flex-col rounded-xl border p-4', dashed && !current && 'border-dashed', current && 'border-primary ring-1 ring-primary/30')} data-testid={`plan-card-${testId}`}>
      <div className="flex items-center gap-2 font-semibold">
        {name}
        {current && <Badge variant="outline">Current</Badge>}
      </div>
      <p className="text-sm text-muted-foreground xl:min-h-10">{tagline}</p>
      <div className="mt-3">{price}</div>
      <div className="mt-4 min-h-9">{action}</div>
      {note && <p className="mt-2 text-center text-xs text-muted-foreground">{note}</p>}
      <div className="mt-4 border-t pt-4">
        <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Included</div>
        <ul className="space-y-1.5 text-sm">
          {features.map((f) => (
            <li key={f} className="flex gap-2">
              <Check className="mt-0.5 size-4 shrink-0 text-success-strong" />
              <span className="min-w-0 first-letter:uppercase">{f}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

function PlanSection({ orgId, onAddCredit, gst = true }: { orgId: string; onAddCredit: (() => void) | null; gst?: boolean }) {
  const qc = useQueryClient()
  const scope: BillingScope = { kind: 'org', id: orgId }
  const q = usePlan(orgId)
  const [confirm, setConfirm] = useState<PlanKey | null>(null)
  const [building, setBuilding] = useState(false)
  const [agencyOpen, setAgencyOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (q.data && window.location.hash === '#plan') document.getElementById('plan')?.scrollIntoView({ block: 'start' })
    // From the agency sign-up path: open the Agency plan picker once.
    if (q.data?.agency.enabled && q.data.plan !== 'agency' && new URLSearchParams(window.location.search).get('agency') === '1') setAgencyOpen(true)
  }, [q.data])
  const p = q.data
  if (q.isLoading) return <Skeleton className="h-72 w-full" />
  if (!p) return null
  const cur = p.currency
  const pro = p.catalogue.find((c) => c.key === 'pro')!
  const periodEnd = p.current_period_end ? formatDate(p.current_period_end) : null
  const paid = p.plan === 'pro' || p.plan === 'custom' || p.plan === 'agency'
  const showAgency = p.agency.enabled || p.plan === 'agency'
  const cheapest = Math.min(...p.custom.catalogue.limits.map((l) => l.price), ...p.custom.catalogue.features.map((f) => f.price))
  const customItems = p.custom.items ? describeCustom(p.custom.catalogue, p.custom.items) : []
  const scheduledName =
    p.scheduled_plan === 'custom'
      ? p.plan === 'custom'
        ? 'a smaller Custom plan'
        : 'Custom'
      : p.scheduled_plan === 'agency'
        ? `the Agency plan with ${p.agency.scheduled_items?.clients ?? ''} clients`
        : p.scheduled_plan === 'pro'
          ? 'Pro'
          : 'Starter'
  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: bqk.all })
      toast.success(done)
      setConfirm(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const proStarts = new Date()
  const proEnds = new Date(proStarts)
  proEnds.setMonth(proEnds.getMonth() + 1)
  return (
    <section id="plan" className="scroll-mt-20 space-y-4" data-testid="plan-section">
      {p.status === 'past_due' && (
        <div className="flex flex-col gap-3 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong sm:flex-row sm:items-center" data-testid="plan-past-due">
          <TriangleAlert className="hidden size-4 shrink-0 sm:block" />
          <div className="min-w-0 flex-1">
            <strong>{p.name} plan renewal is past due.</strong> Your wallet could not cover {formatMoney(p.next_charge.total || pro.price, cur)}. We retry automatically
            {p.grace_ends_at ? `; add credit before ${formatDate(p.grace_ends_at)} to keep ${p.name}.` : '.'}
          </div>
          {onAddCredit && (
            <Button size="sm" onClick={onAddCredit}>
              <Plus /> Add credit
            </Button>
          )}
        </div>
      )}
      {p.scheduled_plan && (
        <div className="flex flex-col gap-3 rounded-lg border bg-muted/40 px-4 py-3 text-sm sm:flex-row sm:items-center" data-testid="plan-scheduled">
          <CalendarClock className="hidden size-4 shrink-0 text-muted-foreground sm:block" />
          <div className="min-w-0 flex-1">
            You switch to <strong>{scheduledName}</strong>
            {p.scheduled_plan === 'custom' && p.custom.scheduled_price !== null ? ` (${formatMoney(p.custom.scheduled_price, cur)}/month)` : ''}
            {p.scheduled_plan === 'agency' && p.agency.scheduled_price !== null ? ` (${formatMoney(p.agency.scheduled_price, cur)}/month)` : ''} on{' '}
            {p.scheduled_change_at ? formatDate(p.scheduled_change_at) : 'the end of this period'}. Your {p.name} plan stays active until then.
          </div>
          {p.can_manage && (
            <Button size="sm" variant="outline" loading={busy} onClick={() => run(() => billingApi.cancelPlanChange(scope), `You keep ${p.name}`)}>
              <Undo2 /> Keep {p.name}
            </Button>
          )}
        </div>
      )}
      <Card>
        <CardHeader className="gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <CardTitle className="flex flex-wrap items-center gap-2">
              Plan
              <Badge variant={paid ? 'default' : 'secondary'} data-testid="current-plan">
                {p.plan === 'pro' && <Sparkles className="size-3" />}
                {p.plan === 'custom' && <SlidersHorizontal className="size-3" />}
                {p.plan === 'agency' && <Building2 className="size-3" />} {p.name}
              </Badge>
              <Badge variant={p.status === 'past_due' ? 'warning' : 'success'}>{p.status === 'past_due' ? 'Past due' : 'Active'}</Badge>
            </CardTitle>
            <CardDescription>Plan fees and every charge come from your {cur} wallet. No card on file, no surprises.</CardDescription>
          </div>
          <div className="text-sm sm:text-right" data-testid="next-charge">
            {p.next_charge.date ? (
              <>
                <div className="text-muted-foreground">Next renewal</div>
                <div className="font-medium tabular-nums">
                  {formatMoney(p.next_charge.total, cur)} on {formatDate(p.next_charge.date)}
                </div>
              </>
            ) : p.scheduled_plan && periodEnd ? (
              <div className="text-muted-foreground">No renewal: {p.name} ends {periodEnd}</div>
            ) : (
              <div className="text-muted-foreground">No monthly plan fee</div>
            )}
            {p.recurring.numbers > 0 && <div className="text-xs text-muted-foreground">Includes {formatMoney(p.recurring.numbers, cur)} phone number rental (last 30 days)</div>}
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          <div className={cn('grid grid-cols-1 gap-4 md:grid-cols-2', showAgency ? '2xl:grid-cols-4' : 'xl:grid-cols-3')} data-testid="plan-compare">
            {p.catalogue.map((c) => {
              const current = c.key === p.plan
              let action: ReactNode = null
              if (c.key === 'pro') {
                if (p.can_manage && (p.plan !== 'pro' || p.status === 'past_due'))
                  action = (
                    <Button className="w-full" onClick={() => setConfirm('pro')} data-testid="upgrade-pro">
                      <Sparkles /> {p.plan === 'pro' && p.status === 'past_due' ? 'Pay and stay on Pro' : 'Upgrade to Pro'}
                    </Button>
                  )
              } else if (c.key === 'starter') {
                if (p.can_manage && paid && p.scheduled_plan !== 'starter')
                  action = (
                    <Button variant="outline" className="w-full" onClick={() => setConfirm('starter')} data-testid="switch-starter">
                      Switch to Starter
                    </Button>
                  )
                else if (p.scheduled_plan === 'starter' && p.scheduled_change_at)
                  action = (
                    <Button variant="outline" className="w-full" disabled>
                      <CalendarClock /> Starts {formatDate(p.scheduled_change_at)}
                    </Button>
                  )
              }
              if (!action && current)
                action = (
                  <Button variant="outline" className="w-full" disabled>
                    <Check /> Current plan
                  </Button>
                )
              return (
                <PlanTile
                  key={c.key}
                  testId={c.key}
                  name={c.name}
                  tagline={c.tagline}
                  current={current}
                  price={
                    <>
                      <div className="text-2xl font-semibold tabular-nums" data-testid={`plan-price-${c.key}`}>
                        {c.price ? formatMoney(c.price, cur) : 'Free'}
                        {c.price > 0 && <span className="text-sm font-normal text-muted-foreground">/month{cur === 'INR' && gst ? ' + GST' : ''}</span>}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {c.price > 0 && cur === 'INR' && gst
                          ? 'GST is charged when you add credit'
                          : c.price > 0 && cur === 'AED'
                            ? 'No UAE VAT charged (reverse charge)'
                            : c.usage_discount > 0
                              ? `${Math.round(c.usage_discount * 100)}% off usage`
                              : 'Usage at standard rates'}
                      </div>
                    </>
                  }
                  action={action}
                  note={
                    p.can_manage && c.key === 'pro' && p.plan === 'pro' && p.scheduled_plan === null && p.status === 'active' ? (
                      <>
                        Need less?{' '}
                        <button type="button" className="font-medium text-primary hover:underline" onClick={() => setBuilding(true)}>
                          Build a Custom plan
                        </button>
                      </>
                    ) : null
                  }
                  features={c.features}
                />
              )
            })}
            <PlanTile
              testId="custom"
              name="Custom"
              tagline="Starter plus exactly the extras you need."
              current={p.plan === 'custom'}
              dashed
              price={
                p.plan === 'custom' && p.custom.price !== null ? (
                  <>
                    <div className="text-2xl font-semibold tabular-nums" data-testid="plan-price-custom">
                      {formatMoney(p.custom.price, cur)}
                      <span className="text-sm font-normal text-muted-foreground">/month{cur === 'INR' && gst ? ' + GST' : ''}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">Usage at standard rates</div>
                  </>
                ) : (
                  <>
                    <div className="text-2xl font-semibold tabular-nums" data-testid="plan-price-custom">
                      <span className="text-sm font-normal text-muted-foreground">from </span>
                      {formatMoney(cheapest, cur)}
                    </div>
                    <div className="text-xs text-muted-foreground">per item, per month</div>
                  </>
                )
              }
              action={
                p.can_manage ? (
                  <Button variant={p.plan === 'custom' ? 'outline' : 'secondary'} className="w-full" onClick={() => setBuilding(true)} data-testid="build-custom">
                    <SlidersHorizontal /> {p.plan === 'custom' ? (p.status === 'past_due' ? 'Pay and keep Custom' : 'Change Custom plan') : 'Build your plan'}
                  </Button>
                ) : p.plan === 'custom' ? (
                  <Button variant="outline" className="w-full" disabled>
                    <Check /> Current plan
                  </Button>
                ) : null
              }
              features={
                p.plan === 'custom'
                  ? ['Everything in Starter', ...customItems]
                  : ['Everything in Starter', 'Add team members, contacts, workflows, chatbots and more', 'Pick only the Pro features you use', 'Change it any time: bigger plans apply now, smaller ones at renewal']
              }
            />
            {showAgency && (
              <PlanTile
                testId="agency"
                name="Agency"
                tagline="For agencies: run every client's leads from one account."
                current={p.plan === 'agency'}
                price={
                  <>
                    <div className="text-2xl font-semibold tabular-nums" data-testid="plan-price-agency">
                      {p.plan === 'agency' && p.agency.price !== null ? null : <span className="text-sm font-normal text-muted-foreground">from </span>}
                      {formatMoney(p.plan === 'agency' && p.agency.price !== null ? p.agency.price : p.agency.catalogue.base_price, cur)}
                      <span className="text-sm font-normal text-muted-foreground">/month{cur === 'INR' && gst ? ' + GST' : ''}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {p.plan === 'agency' && p.agency.items
                        ? `${p.agency.items.clients} client workspaces`
                        : `${p.agency.catalogue.included_clients} clients, then ${formatMoney(p.agency.catalogue.extra_client_price, cur)} each`}
                    </div>
                  </>
                }
                action={
                  p.can_manage && p.agency.enabled ? (
                    <Button variant={p.plan === 'agency' ? 'outline' : 'secondary'} className="w-full" onClick={() => setAgencyOpen(true)} data-testid="open-agency">
                      <Building2 /> {p.plan === 'agency' ? (p.status === 'past_due' ? 'Pay and keep Agency' : 'Change client workspaces') : 'Start Agency plan'}
                    </Button>
                  ) : p.plan === 'agency' ? (
                    <Button variant="outline" className="w-full" disabled>
                      <Check /> Current plan
                    </Button>
                  ) : null
                }
                features={p.agency.catalogue.features}
              />
            )}
          </div>
          <div>
            <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Usage and limits</div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="plan-usage">
              {Object.keys(p.limits)
                .filter((k) => k in p.usage)
                .map((k) => (
                  <UsageMeter key={k} label={LIMIT_LABEL[k] ?? k} used={p.usage[k]} limit={p.limits[k]} />
                ))}
            </div>
          </div>
        </CardContent>
      </Card>
      <ConfirmDialog
        open={confirm === 'pro'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={p.plan === 'pro' && p.status === 'past_due' ? 'Pay the Pro renewal' : 'Upgrade to Pro'}
        description={
          <>
            {(p.plan === 'custom' || p.plan === 'agency') && p.status === 'active' && `The unused part of your ${p.name} plan this month is credited back to your wallet first. Then `}
            <strong>{formatMoney(pro.price, cur)}</strong> will be charged from your wallet now
            {p.plan === 'pro' && p.status === 'past_due' ? ' for the overdue month' : ` for ${formatDate(proStarts.toISOString())} – ${formatDate(proEnds.toISOString())}`}. Pro then renews monthly from the wallet; you can switch back to
            Starter any time. Available now: {formatMoney(p.available, cur)}.
          </>
        }
        confirmLabel={`Pay ${formatMoney(pro.price, cur)}`}
        loading={busy}
        onConfirm={() => run(() => billingApi.changePlan(scope, 'pro'), 'You are on Pro')}
      >
        {p.available < pro.price && p.plan !== 'custom' && p.plan !== 'agency' && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">
            Your available balance is too low. Add credit first.
          </p>
        )}
      </ConfirmDialog>
      <ConfirmDialog
        open={confirm === 'starter'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Switch to Starter"
        description={
          p.status === 'past_due'
            ? 'Nothing is charged. You move to Starter now, with standard usage rates and Starter limits.'
            : `Nothing is charged now. You keep ${p.name} until ${periodEnd ?? 'the end of this period'}, then move to Starter with standard usage rates and Starter limits. You can undo this until then.`
        }
        confirmLabel="Switch to Starter"
        loading={busy}
        onConfirm={() => run(() => billingApi.changePlan(scope, 'starter'), p.status === 'past_due' ? 'You are on Starter' : 'Switch to Starter scheduled')}
      />
      {building && <CustomPlanBuilder orgId={orgId} plan={p} open={building} onOpenChange={setBuilding} onAddCredit={onAddCredit} gst={gst} />}
      {agencyOpen && <AgencyPlanDialog orgId={orgId} plan={p} open={agencyOpen} onOpenChange={setAgencyOpen} onAddCredit={onAddCredit} gst={gst} />}
    </section>
  )
}
const CHANNEL_LABEL: Record<string, string> = { email: 'Email', sms: 'SMS', voice: 'Voice', chat: 'Chatbot', ai: 'AI' }

function TopUpDialog({ scope, currency, open, onOpenChange }: { scope: BillingScope; currency: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient()
  const presets = currency === 'INR' ? [500, 2000, 10000] : currency === 'AED' ? [50, 200, 700] : [10, 50, 200]
  const [amount, setAmount] = useState(String(presets[1]))
  const [busy, setBusy] = useState(false)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add test credit</DialogTitle>
          <DialogDescription>Simulation mode: this credit is not real money and nothing is charged. Live payments are added when the platform goes live.</DialogDescription>
        </DialogHeader>
        <div className="flex gap-2">
          {presets.map((p) => (
            <Button key={p} variant={Number(amount) === p ? 'default' : 'outline'} size="sm" onClick={() => setAmount(String(p))}>
              {formatMoney(p, currency)}
            </Button>
          ))}
        </div>
        <Field label={`Amount (${currency})`} htmlFor="tu-amount">
          <Input id="tu-amount" type="number" min={1} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={!(Number(amount) > 0)}
            onClick={async () => {
              setBusy(true)
              try {
                await billingApi.testCredit(scope, Number(amount))
                await qc.invalidateQueries({ queryKey: bqk.all })
                toast.success(`${formatMoney(Number(amount), currency)} test credit added`)
                onOpenChange(false)
              } catch (e) {
                toast.error(errorMessage(e))
              } finally {
                setBusy(false)
              }
            }}
          >
            Add credit
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ThresholdDialog({ scope, currency, value, open, onOpenChange }: { scope: BillingScope; currency: string; value: number; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient()
  const [v, setV] = useState(String(value))
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Low balance alert</DialogTitle>
          <DialogDescription>Owners and admins are notified when the balance drops below this amount (at most once a day).</DialogDescription>
        </DialogHeader>
        <Field label={`Alert below (${currency})`} htmlFor="th">
          <Input id="th" type="number" min={0} value={v} onChange={(e) => setV(e.target.value)} />
        </Field>
        <DialogFooter>
          <Button
            onClick={async () => {
              try {
                await billingApi.threshold(scope, Number(v))
                await qc.invalidateQueries({ queryKey: bqk.all })
                onOpenChange(false)
              } catch (e) {
                toast.error(errorMessage(e))
              }
            }}
          >
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function Transactions({ scope, currency, appName }: { scope: BillingScope; currency: string; appName?: string }) {
  const [type, setType] = useState('')
  const [page, setPage] = useState(1)
  const filterKey = scope.kind === 'org' ? scope.app : scope.id
  // A new application filter starts again from the first page.
  useEffect(() => setPage(1), [filterKey])
  const q = useTransactions(scope, { page, page_size: 20, type: type || undefined })
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <CardTitle>Transactions</CardTitle>
          <CardDescription>{appName ? `Charges made by ${appName}.` : 'The complete ledger. Entries are never edited or removed.'}</CardDescription>
        </div>
        <Button variant="outline" size="sm" onClick={() => downloadFile(billingApi.exportUrl(scope), 'wallet-transactions.csv').catch((e) => toast.error(errorMessage(e)))}>
          <Download /> Export CSV
        </Button>
      </CardHeader>
      <div className="flex flex-wrap gap-1 border-y p-3">
        {[['', 'All'], ['usage', 'Usage'], ['subscription', 'Plan'], ['recurring', 'Recurring'], ['test_credit', 'Test credit'], ['trial_credit', 'Trial'], ['referral_credit', 'Referral'], ['credit', 'Credit'], ['adjustment', 'Adjustments']].map(([k, l]) => (
          <button key={k} onClick={() => { setType(k!); setPage(1) }} className={cn('rounded-full px-3 py-1.5 text-xs font-medium transition', type === k ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}>
            {l}
          </button>
        ))}
      </div>
      {q.isLoading ? (
        <LoadingRows />
      ) : !q.data?.items.length ? (
        <p className="p-6 text-center text-sm text-muted-foreground" data-testid="tx-empty">{appName ? `No charges by ${appName} yet.` : 'No transactions yet.'}</p>
      ) : (
        <>
          <Table>
            <THead>
              <TR>
                <TH>Date</TH>
                <TH>Description</TH>
                <TH>Type</TH>
                <TH className="text-right">Amount</TH>
                <TH className="text-right">Balance</TH>
              </TR>
            </THead>
            <TBody>
              {q.data.items.map((t) => (
                <TR key={t.id} data-testid="tx-row">
                  <TD className="whitespace-nowrap text-xs text-muted-foreground">{formatDateTime(t.created_at)}</TD>
                  <TD>
                    <div className="text-sm">{t.description}</div>
                    {t.type === 'subscription' && t.meta.period_end && <div className="text-xs text-muted-foreground">Monthly plan fee · renews {formatDate(t.meta.period_end)}</div>}
                    {t.type === 'recurring' && <div className="text-xs text-muted-foreground">Monthly fee{t.meta.original_currency && t.meta.original_currency !== currency ? ` · ${formatMoney(t.meta.original_amount, t.meta.original_currency)} converted` : ''}</div>}
                    {t.channel === 'ai' && t.meta.models && (
                      <div className="text-xs text-muted-foreground" data-testid="tx-ai-meta">
                        Metered · {t.meta.models.join(', ')} · {(t.meta.input_tokens ?? 0) + (t.meta.output_tokens ?? 0)} tokens
                      </div>
                    )}
                    {t.meta.units !== undefined && (
                      <div className="text-xs text-muted-foreground">
                        {t.meta.units} {t.channel === 'voice' ? 'calls charged' : 'emails'}
                        {t.meta.original_currency && t.meta.original_currency !== currency && ` · ${formatMoney(t.meta.original_amount, t.meta.original_currency)} converted`}
                        {t.meta.plan_discount ? ` · ${Math.round(t.meta.plan_discount * 100)}% plan discount` : ''}
                      </div>
                    )}
                  </TD>
                  <TD>
                    <Badge variant={DEBIT_TYPES.has(t.type) ? 'secondary' : 'success'}>
                      {t.channel ? `${TYPE_LABEL[t.type] ?? t.type} · ${CHANNEL_LABEL[t.channel] ?? t.channel}` : t.type === 'recurring' && t.reference_type ? `${TYPE_LABEL.recurring} · ${t.reference_type.replace(/_/g, ' ')}` : (TYPE_LABEL[t.type] ?? t.type)}
                    </Badge>
                  </TD>
                  <TD className={cn('text-right tabular-nums', t.amount < 0 ? '' : 'text-success-strong')}>
                    {t.amount < 0 ? '−' : '+'}
                    {formatMoney(Math.abs(t.amount), currency)}
                  </TD>
                  <TD className="text-right tabular-nums text-muted-foreground">{formatMoney(t.balance_after, currency)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />
        </>
      )}
    </Card>
  )
}

const PROVIDER_NAME: Record<string, string> = { razorpay: 'Razorpay', cashfree: 'Cashfree', stripe: 'Stripe' }

const PROVIDER_BLURB: Record<string, (local: boolean) => string> = {
  razorpay: (local) => (local ? 'UPI, cards, net banking and wallets' : 'International credit and debit cards'),
  cashfree: () => 'UPI, cards, net banking and wallets',
  stripe: () => 'Cards and Apple Pay / Google Pay',
}

/** Provider logos (official artwork in public/brands); providers without one show their name. */
function ProviderMark({ provider }: { provider: string }) {
  if (provider === 'cashfree') {
    return (
      <>
        <img src="/brands/cashfree.svg" alt="Cashfree Payments" className="h-5 w-auto dark:hidden" />
        <img src="/brands/cashfree-white.svg" alt="Cashfree Payments" className="hidden h-5 w-auto dark:block" />
      </>
    )
  }
  return <span className="text-sm font-semibold">{PROVIDER_NAME[provider] ?? provider}</span>
}

/** The payment providers the platform offers (from the server: Cashfree for now). */
function PaymentMethods({ currency, providers, value, onChange }: { currency: string; providers: string[]; value: string; onChange: (p: string) => void }) {
  const local = currency === 'INR'
  return (
    <div className="space-y-2">
      <div className="text-sm font-medium" id="pay-with">
        Pay with
      </div>
      <div className={cn('grid gap-2', providers.length > 1 && 'sm:grid-cols-2')} role="radiogroup" aria-labelledby="pay-with">
        {providers.map((p) => {
          const on = p === value
          return (
            <button
              key={p}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={PROVIDER_NAME[p] ?? p}
              onClick={() => onChange(p)}
              className={cn('rounded-lg p-3 text-left transition-colors', on ? 'border-2 border-primary bg-primary/5' : 'border hover:border-primary/50 hover:bg-muted/40')}
              data-testid={`method-${p}`}
            >
              <div className="flex items-center justify-between gap-2">
                <ProviderMark provider={p} />
                <span className={cn('flex size-4 items-center justify-center rounded-full border', on ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/40')}>
                  {on && <Check className="size-3" />}
                </span>
              </div>
              <p className="mt-1.5 text-xs text-muted-foreground">{PROVIDER_BLURB[p]?.(local)}</p>
            </button>
          )
        })}
        {/* Other providers are switched off for now (server setting PAYMENT_PROVIDERS). Stripe, when it comes:
        <div role="radio" aria-checked="false" aria-disabled="true" className="rounded-lg border border-dashed p-3 opacity-60" data-testid="method-stripe">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-semibold">Stripe</span>
            <Badge variant="outline">Coming soon</Badge>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">{PROVIDER_BLURB.stripe(local)}</p>
        </div>
        */}
      </div>
    </div>
  )
}

const PHONE_KEY = 'lo.pay.phone'

function PayDialog({ scope, currency, min, max, providers, open, onOpenChange, onNeedDetails }: { scope: BillingScope; currency: string; min: number; max: number; providers: string[]; open: boolean; onOpenChange: (o: boolean) => void; onNeedDetails: () => void }) {
  const presets = currency === 'INR' ? [1000, 5000, 20000] : currency === 'AED' ? [100, 500, 2000] : [25, 100, 500]
  const [amount, setAmount] = useState(String(presets[1]))
  const [provider, setProvider] = useState(providers[0])
  const [phone, setPhone] = useState(() => localStorage.getItem(PHONE_KEY) ?? '')
  const [busy, setBusy] = useState(false)
  const n = Number(amount)
  const orgId = scope.kind === 'org' ? scope.id : scope.orgId
  const profile = useBillingProfile(orgId, open)
  // AED: only VAT-registered UAE businesses can pay, so a TRN is required too.
  const needsDetails = !!profile.data?.required && (!profile.data.profile || (!!profile.data.trn_required && !profile.data.profile.trn))
  const name = PROVIDER_NAME[provider] ?? provider
  // Cashfree needs the payer's 10-digit Indian mobile (a +91 or 0 prefix is fine).
  const needsPhone = provider === 'cashfree'
  const digits = phone.replace(/\D/g, '').replace(/^(91|0)(?=\d{10}$)/, '')
  const phoneOk = !needsPhone || /^[6-9]\d{9}$/.test(digits)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add credit</DialogTitle>
          <DialogDescription>You pay on {name}'s secure page. Credit is added the moment the payment is confirmed, and we email you a receipt with your tax invoice.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap gap-2">
          {presets.map((p) => (
            <Button key={p} variant={n === p ? 'default' : 'outline'} size="sm" onClick={() => setAmount(String(p))}>
              {formatMoney(p, currency)}
            </Button>
          ))}
        </div>
        <Field label={`Amount (${currency})`} htmlFor="pay-amount" hint={`Minimum top-up ${formatMoney(min, currency)}; up to ${formatMoney(max, currency)} per payment.`}>
          <Input id="pay-amount" type="number" min={min} max={max} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        {n >= min && n <= max && (
          <GstBreakdown
            orgId={orgId}
            amount={n}
            onNeedDetails={() => {
              onOpenChange(false)
              onNeedDetails()
            }}
          />
        )}
        <PaymentMethods currency={currency} providers={providers} value={provider} onChange={setProvider} />
        {needsPhone && (
          <Field label="Mobile number" htmlFor="pay-phone" hint="Cashfree asks for the payer's mobile number. It is used for this payment only." error={phone && !phoneOk ? 'Enter a 10-digit Indian mobile number' : undefined}>
            <Input id="pay-phone" type="tel" inputMode="tel" autoComplete="tel" placeholder="98765 43210" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </Field>
        )}
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Lock className="size-3" /> Card and bank details are entered on {name} only; Lead Orbit never sees them.
        </p>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={!(n >= min && n <= max) || needsDetails || profile.isLoading || !phoneOk}
            data-testid="pay-continue"
            onClick={async () => {
              setBusy(true)
              try {
                if (needsPhone) localStorage.setItem(PHONE_KEY, digits)
                const r = await billingApi.checkout(scope, n, provider, needsPhone ? digits : undefined)
                window.location.assign(r.checkout_url)
              } catch (e) {
                toast.error(errorMessage(e))
                setBusy(false)
              }
            }}
          >
            <CreditCard /> Continue to {name}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const RAZORPAY_PARAMS = ['razorpay_payment_id', 'razorpay_payment_link_id', 'razorpay_payment_link_reference_id', 'razorpay_payment_link_status', 'razorpay_signature']

/**
 * Back from the payment page: ask the server to check with Razorpay or Cashfree (it credits the wallet and emails the receipt), and keep
 * checking for a couple of minutes while the bank confirms. The webhook and a background check credit it too.
 */
function PaymentStatus({ scope, id, currency, onClose }: { scope: BillingScope; id: string; currency: string; onClose: () => void }) {
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const [started] = useState(() => Date.now())
  const [callback] = useState(() => Object.fromEntries(RAZORPAY_PARAMS.map((k) => [k, params.get(k) ?? '']).filter(([, v]) => v)))
  const orgId = scope.kind === 'org' ? scope.id : scope.orgId
  const q = useQuery({
    queryKey: ['billing', 'payment', id],
    queryFn: async () => {
      const p = await billingApi.confirmPayment(scope, id, callback)
      if (p.status === 'paid') qc.invalidateQueries({ queryKey: bqk.all })
      return p
    },
    refetchInterval: (query) => (query.state.data?.status === 'pending' && Date.now() - started < 3 * 60_000 ? 3000 : false),
    retry: 1,
  })
  const p = q.data
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!p) return <Skeleton className="h-20 w-full" />
  const gross = formatMoney(p.gross_amount ?? p.amount, currency)
  const pname = PROVIDER_NAME[p.provider] ?? p.provider
  if (p.status === 'paid') {
    return (
      <Card className="border-success-border bg-success-soft/40" data-testid="payment-status">
        <CardContent className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
          <div className="flex size-11 shrink-0 items-center justify-center rounded-full bg-success-soft text-success-strong">
            <CheckCircle2 className="size-6" />
          </div>
          <div className="min-w-0 flex-1 space-y-1">
            <div className="text-base font-semibold">Payment successful: {formatMoney(p.amount, currency)} added to your wallet</div>
            <div className="text-sm text-muted-foreground">
              You paid {gross}
              {p.tax_amount ? ` (including ${formatMoney(p.tax_amount, currency)} GST)` : ''}
              {p.method_label ? ` with ${p.method_label}${p.method_detail ? ` · ${p.method_detail}` : ''}` : ''}.
              {p.invoice_number ? ` ${p.tax_amount ? 'Invoice' : 'Receipt'} ${p.invoice_number} is on its way to your billing email.` : ''}
            </div>
            {p.provider_payment_id && <div className="text-xs text-muted-foreground">{PROVIDER_NAME[p.provider] ?? p.provider} payment ID: {p.provider_payment_id}</div>}
          </div>
          <div className="flex shrink-0 gap-2">
            {p.invoice_id && (
              <Button variant="outline" size="sm" onClick={() => downloadFile(billingApi.invoicePdfUrl(orgId, p.invoice_id!), `${p.invoice_number ?? 'invoice'}.pdf`)}>
                <Download /> Invoice
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={onClose}>
              Done
            </Button>
          </div>
        </CardContent>
      </Card>
    )
  }
  const waiting = p.status === 'pending'
  const gaveUp = waiting && Date.now() - started >= 3 * 60_000
  return (
    <div className={cn('flex flex-col gap-3 rounded-lg border px-4 py-3 text-sm sm:flex-row sm:items-center', waiting ? 'bg-accent/40' : 'border-danger-border bg-danger-soft text-danger-strong')} data-testid="payment-status">
      {waiting && !gaveUp ? <Loader2 className="size-4 shrink-0 animate-spin" /> : <TriangleAlert className="size-4 shrink-0" />}
      <div className="min-w-0 flex-1">
        {waiting
          ? gaveUp
            ? `${pname} hasn't confirmed the payment of ${gross} yet. If money left your account, the credit is added automatically as soon as ${pname} confirms it (usually within minutes), and we email you the receipt.`
            : `Confirming your payment of ${gross} with ${pname}…`
          : `The payment was not completed${p.failure_reason ? ` (${p.failure_reason})` : ''}. No money was taken for this attempt and no credit was added.`}
      </div>
      <Button variant="ghost" size="sm" onClick={onClose}>
        {waiting ? 'Hide' : 'Dismiss'}
      </Button>
    </div>
  )
}

const PAYMENT_STATUS: Record<string, { label: string; variant: 'success' | 'warning' | 'destructive' | 'outline' }> = {
  paid: { label: 'Paid', variant: 'success' },
  pending: { label: 'Pending', variant: 'warning' },
  failed: { label: 'Failed', variant: 'destructive' },
  expired: { label: 'Expired', variant: 'outline' },
}

/** Every online top-up attempt, newest first, with the receipt for paid ones. */
function PaymentsCard({ scope, currency }: { scope: BillingScope; currency: string }) {
  const [page, setPage] = useState(1)
  const orgId = scope.kind === 'org' ? scope.id : scope.orgId
  const q = useQuery({ queryKey: ['billing', 'org', orgId, 'payments', page], queryFn: () => billingApi.payments(scope, { page, page_size: 20 }) })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Payments</CardTitle>
        <CardDescription>Every online top-up (Razorpay or Cashfree). Paid ones have a tax invoice.</CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {q.isLoading ? (
          <LoadingRows />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.items.length ? (
          <EmptyState icon={CreditCard} title="No payments yet" description="Top-ups you pay online appear here, with their receipts." />
        ) : (
          <>
            <Table>
              <THead>
                <TR>
                  <TH>Date</TH>
                  <TH>Status</TH>
                  <TH>Paid with</TH>
                  <TH className="text-right">Credit</TH>
                  <TH className="text-right">Total paid</TH>
                  <TH>Invoice</TH>
                </TR>
              </THead>
              <TBody>
                {q.data.items.map((p) => {
                  const st = PAYMENT_STATUS[p.status] ?? PAYMENT_STATUS.pending
                  return (
                    <TR key={p.id} data-testid="payment-row">
                      <TD className="whitespace-nowrap">{formatDateTime(p.paid_at ?? p.created_at)}</TD>
                      <TD>
                        <Badge variant={st.variant}>{st.label}</Badge>
                      </TD>
                      <TD className="text-sm">
                        {p.method_label ?? '—'}
                        <div className="text-xs text-muted-foreground">{[p.method_detail, `via ${PROVIDER_NAME[p.provider] ?? p.provider}`].filter(Boolean).join(' · ')}</div>
                      </TD>
                      <TD className="text-right tabular-nums">{formatMoney(p.amount, currency)}</TD>
                      <TD className="text-right font-medium tabular-nums">
                        {formatMoney(p.gross_amount, currency)}
                        {(p.refunds ?? []).map((r) => (
                          <div key={r.id} className={cn('text-xs font-normal', r.status === 'failed' ? 'text-muted-foreground line-through' : 'text-warning-strong')} data-testid="payment-refund">
                            −{formatMoney(r.amount, currency)} {r.status === 'success' ? 'refunded' : r.status === 'pending' ? 'refund in progress' : 'refund failed'}
                          </div>
                        ))}
                      </TD>
                      <TD>
                        {(p.refunds ?? []).map((r) =>
                          r.document ? (
                            <Button key={r.id} variant="ghost" size="sm" onClick={() => downloadFile(billingApi.invoicePdfUrl(orgId, r.document!.id), `${r.document!.number}.pdf`)} aria-label={`Download ${r.document.label} ${r.document.number}`}>
                              <Download /> {r.document.number}
                            </Button>
                          ) : null,
                        )}
                        {p.invoice_id ? (
                          <Button variant="ghost" size="sm" onClick={() => downloadFile(billingApi.invoicePdfUrl(orgId, p.invoice_id!), `${p.invoice_number ?? 'invoice'}.pdf`)}>
                            <Download /> {p.invoice_number}
                          </Button>
                        ) : (
                          <span className="text-xs text-muted-foreground">{p.failure_reason ?? '—'}</span>
                        )}
                      </TD>
                    </TR>
                  )
                })}
              </TBody>
            </Table>
            <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />
          </>
        )}
      </CardContent>
    </Card>
  )
}

/** The one Billing page: the organization's wallet and plan, with an optional "show one application" filter. */
export function BillingPage() {
  const { orgId } = useParams()
  const { org, apps } = useWorkspace()
  const [params, setParams] = useSearchParams()
  const orgKey = orgId ?? org!.id
  // Wallet actions (top-up, plan, alert level) always act on the organization.
  const scope: BillingScope = { kind: 'org', id: orgKey }
  // ?app=<id> narrows usage figures and the ledger to one application.
  const appFilter = apps.some((a) => a.id === params.get('app')) ? params.get('app')! : undefined
  const filteredApp = apps.find((a) => a.id === appFilter)
  const view: BillingScope = { kind: 'org', id: orgKey, app: appFilter }
  const setAppFilter = (id: string) => {
    const next = new URLSearchParams(params)
    if (id) next.set('app', id)
    else next.delete('app')
    setParams(next, { replace: true })
  }
  const q = useBilling(view)
  const paymentId = params.get('payment')
  const wantsTopUp = params.get('topup') === '1'
  const options = useQuery({ queryKey: ['billing', 'options', orgKey], queryFn: () => billingApi.paymentOptions(scope), enabled: !!q.data && !q.data.test_mode })
  const [pay, setPay] = useState(false)
  const [topUp, setTopUp] = useState(false)
  const [threshold, setThreshold] = useState(false)
  const s = q.data
  const cur = s?.currency ?? 'USD'
  // ?tab=invoices|statements|details opens a tab (the invoice email links to Invoices).
  const tab = ['payments', 'invoices', 'statements', 'details'].includes(params.get('tab') ?? '') ? params.get('tab')! : 'transactions'
  const setTab = (t: string) => {
    const next = new URLSearchParams(params)
    if (t === 'transactions') next.delete('tab')
    else next.set('tab', t)
    setParams(next, { replace: true })
  }
  // Leave the 'back from the payment page' state: drop ?payment and the razorpay_* parameters from the address.
  const closePayment = () => {
    const next = new URLSearchParams(params)
    next.delete('payment')
    RAZORPAY_PARAMS.forEach((k) => next.delete(k))
    setParams(next, { replace: true })
  }
  const openDetails = () => {
    setTab('details')
    window.setTimeout(() => document.getElementById('billing-tabs')?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 50)
  }
  // INR wallets need billing details (for GST invoices) before the first online top-up; AED wallets need them
  // with a TRN (UAE VAT-registered businesses only). The billing details tab shows the TRN even in test mode.
  const uaeWallet = s?.currency === 'AED'
  const profile = useBillingProfile(orgKey, !!s && (uaeWallet || (!s.test_mode && s.currency === 'INR')) && s.can_manage)
  const needsDetails = !!profile.data?.required && (!profile.data.profile || (uaeWallet && !profile.data.profile.trn))
  // ?topup=1 (from "Add credit" on an out-of-credit toast or the low-balance chip) opens the right dialog.
  useEffect(() => {
    if (!wantsTopUp || !s) return
    if (!s.can_manage) return
    if (s.test_mode) setTopUp(true)
    else if (options.data?.provider) setPay(true)
    else if (!options.data) return
    const next = new URLSearchParams(params)
    next.delete('topup')
    setParams(next, { replace: true })
  }, [wantsTopUp, s, options.data, params, setParams])
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: 'Billing' }]}
        title="Billing"
        description="Your wallet, plan and every charge. One wallet pays for all applications in this organization."
        actions={
          s?.can_manage &&
          (s.test_mode ? (
            <Button onClick={() => setTopUp(true)}>
              <Plus /> Add test credit
            </Button>
          ) : options.data?.provider ? (
            <Button onClick={() => setPay(true)}>
              <CreditCard /> Add credit
            </Button>
          ) : options.data ? (
            <span className="max-w-xs text-right text-xs text-muted-foreground">Online payment is not set up for {s.currency} wallets yet. Contact support to add credit.</span>
          ) : null)
        }
      />
      {q.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : q.isError || !s ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="space-y-6">
          {paymentId && <PaymentStatus scope={scope} id={paymentId} currency={cur} onClose={closePayment} />}
          {needsDetails && (
            <div className="flex flex-col gap-3 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong sm:flex-row sm:items-center" data-testid="billing-details-prompt">
              <TriangleAlert className="hidden size-4 shrink-0 sm:block" />
              <div className="min-w-0 flex-1">
                {uaeWallet ? (
                  <>
                    <strong>Add your UAE TRN before your first top-up.</strong> Lead Orbit currently sells to VAT-registered UAE businesses. Invoices show your TRN and charge no UAE VAT (reverse charge).
                  </>
                ) : (
                  <>
                    <strong>Add your billing details before your first top-up.</strong> Prices exclude GST; GST is added to each top-up and we email you a tax invoice made out to these details.
                  </>
                )}
              </div>
              <Button size="sm" variant="outline" onClick={openDetails}>
                {uaeWallet ? 'Add your TRN' : 'Add billing details'}
              </Button>
            </div>
          )}
          <PlanSection orgId={orgKey} gst={s.gst !== false} onAddCredit={!s.can_manage ? null : s.test_mode ? () => setTopUp(true) : options.data?.provider ? () => setPay(true) : null} />
          {!s.test_mode && s.currency === 'INR' && <AutopayCard orgId={orgKey} canManage={s.can_manage} />}
          {wantsTopUp && !s.can_manage && (
            <p className="rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong">Only owners and admins can add credit. Ask one of them to top up the wallet.</p>
          )}
          {s.test_mode && (
            <div className="flex items-start gap-3 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong">
              <FlaskConical className="mt-0.5 size-4 shrink-0" />
              <div>
                <strong>Simulation mode.</strong> Trial and test credit are not real money, and usage is charged at platform prices so you can see what campaigns would cost.
              </div>
            </div>
          )}
          {!s.test_mode && s.welcome_credit && (
            <div className="flex items-start gap-3 rounded-lg border bg-muted/30 px-4 py-3 text-sm" data-testid="welcome-credit">
              <Gift className="mt-0.5 size-4 shrink-0 text-primary" />
              <div>
                <strong>Welcome credit.</strong> We added {formatMoney(s.welcome_credit.amount, s.welcome_credit.currency)} on {formatDateTime(s.welcome_credit.granted_at)} so you can try Lead Orbit. It is non-refundable and can’t be withdrawn.
              </div>
            </div>
          )}
          {s.low && (
            <div className="flex items-start gap-3 rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger-strong" data-testid="low-balance">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" />
              <div>Available credit is below your alert level of {formatMoney(s.low_balance_threshold, cur)}. Campaigns that need more than the available credit will not start.</div>
            </div>
          )}
          {s.forecast?.pro_savings && s.forecast.pro_savings.net > 0 && (
            <div className="flex flex-col gap-3 rounded-lg border border-primary/20 bg-accent px-4 py-3 text-sm sm:flex-row sm:items-center" data-testid="pro-savings">
              <Sparkles className="size-4 shrink-0 text-primary" />
              <div className="flex-1">
                <strong>Pro would have saved you {formatMoney(s.forecast.pro_savings.net, cur)} in the last 30 days.</strong> Pro takes 20% off usage ({formatMoney(s.forecast.pro_savings.discount, cur)} on what you spent), more than its {formatMoney(s.forecast.pro_savings.pro_price, cur)} monthly fee, and adds lead scoring, AI agents and unlimited workflows.
              </div>
              <Button size="sm" asChild>
                <a href="#plan">See Pro</a>
              </Button>
            </div>
          )}
          {(apps.length > 1 || appFilter) && (
            <div className="flex flex-col gap-2 rounded-lg border bg-muted/30 px-4 py-3 sm:flex-row sm:items-center" data-testid="billing-app-filter">
              <label htmlFor="billing-app" className="text-sm font-medium">
                Show usage for
              </label>
              <Select id="billing-app" value={appFilter ?? ''} onChange={(e) => setAppFilter(e.target.value)} className="w-full sm:w-64">
                <option value="">All applications</option>
                {apps.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </Select>
              {filteredApp && <span className="text-xs text-muted-foreground">Balance and plan are shared by every application.</span>}
            </div>
          )}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4" data-testid="wallet-kpis">
            <StatCard
              label="Balance"
              value={formatMoney(s.balance, cur)}
              icon={Wallet}
              hint={
                s.forecast?.days_left == null
                  ? `${cur} wallet`
                  : s.forecast.days_left < 1
                    ? 'Runs out today at your current pace'
                    : `Lasts about ${s.forecast.days_left} day${s.forecast.days_left === 1 ? '' : 's'} at your current pace`
              }
            />
            <StatCard label="Available" value={formatMoney(s.available, cur)} icon={Lock} tone={s.available > 0 ? 'success' : undefined} hint={s.held ? `${formatMoney(s.held, cur)} held for running campaigns` : 'Nothing held'} />
            <StatCard label={filteredApp ? `${filteredApp.name} this month` : 'Spent this month'} value={formatMoney(s.month_usage.total, cur)} icon={TrendingDown} hint={Object.entries(s.month_usage.by_channel).map(([k, v]) => `${CHANNEL_LABEL[k]} ${formatMoney(v, cur)}`).join(' · ') || 'No usage yet'} />
            <button className="text-left" onClick={() => s.can_manage && setThreshold(true)} disabled={!s.can_manage} aria-label="Low balance alert">
              <StatCard label="Low balance alert" value={formatMoney(s.low_balance_threshold, cur)} icon={TriangleAlert} hint={s.can_manage ? 'Click to change' : 'Set by owners'} />
            </button>
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Daily usage</CardTitle>
                <CardDescription>Last 30 days, in {cur}.</CardDescription>
              </CardHeader>
              <CardContent className="h-60">
                {s.daily_usage.some((d) => d.amount > 0) ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={s.daily_usage.map((d) => ({ ...d, label: new Date(d.date).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) }))}>
                      <CartesianGrid vertical={false} strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={24} />
                      <YAxis tick={{ fontSize: 11 }} tickLine={false} axisLine={false} width={48} />
                      <ChartTooltip formatter={(v: number) => formatMoney(v, cur)} contentStyle={{ borderRadius: 8, fontSize: 12, background: 'hsl(var(--card))', border: '1px solid hsl(var(--border))' }} cursor={{ fill: 'hsl(var(--muted))' }} />
                      <Bar dataKey="amount" name="Usage" fill="hsl(var(--primary))" radius={[4, 4, 0, 0]} maxBarSize={18} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <EmptyState icon={TrendingDown} title="No usage yet" description="Charges appear here as campaigns and workflows send." />
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Spend by application</CardTitle>
                <CardDescription>This month. Select one to see only its usage.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                {s.per_application.length ? (
                  s.per_application.map((p) => (
                    <button
                      key={p.application_id ?? 'none'}
                      type="button"
                      disabled={!p.application_id}
                      onClick={() => p.application_id && setAppFilter(p.application_id === appFilter ? '' : p.application_id)}
                      className={cn(
                        '-mx-2 flex w-[calc(100%+1rem)] justify-between gap-2 rounded-md px-2 py-1 text-left transition hover:bg-muted/60',
                        p.application_id === appFilter && 'bg-accent text-accent-foreground',
                      )}
                    >
                      <span className="truncate">{p.application}</span>
                      <span className="tabular-nums">{formatMoney(p.spend, cur)}</span>
                    </button>
                  ))
                ) : (
                  <p className="text-muted-foreground">No usage this month.</p>
                )}
                {(appFilter ? s.holds.filter((h) => h.application_id === appFilter) : s.holds).length > 0 && (
                  <div className="border-t pt-3">
                    <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Held for running campaigns</div>
                    {(appFilter ? s.holds.filter((h) => h.application_id === appFilter) : s.holds).map((h) => (
                      <div key={h.id} className="flex justify-between gap-2">
                        <span className="truncate text-muted-foreground">{h.description}</span>
                        <span className="tabular-nums">{formatMoney(h.amount, cur)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
          <Card>
            <CardHeader>
              <CardTitle>Prices</CardTitle>
              <CardDescription>Platform prices in your wallet currency. Usage in another currency is converted at the platform rate.</CardDescription>
            </CardHeader>
            <Table>
              <THead>
                <TR>
                  <TH>Recipients / app in</TH>
                  <TH className="text-right">Email</TH>
                  <TH className="text-right">AI call (per started minute)</TH>
                  <TH className="text-right">Chatbot (per AI reply, from)</TH>
                </TR>
              </THead>
              <TBody>
                {s.pricing.map((p) => (
                  <TR key={p.country}>
                    <TD>
                      <span className="inline-flex items-center gap-2">
                        <CountryFlag code={p.country} /> {countryName(p.country)}
                      </span>
                    </TD>
                    <TD className="text-right tabular-nums">{formatMoney(p.email, cur)}</TD>
                    <TD className="text-right tabular-nums">{p.voice_ai_minute != null ? formatMoney(p.voice_ai_minute, cur) : '—'}</TD>
                    <TD className="text-right tabular-nums">{p.chat_reply != null ? formatMoney(p.chat_reply, cur) : '—'}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <dl className="grid gap-x-6 gap-y-3 border-t px-5 py-4 text-sm sm:grid-cols-2" data-testid="ai-prices">
              {s.ai_pricing && (
                <div>
                  <dt className="font-medium">AI Assistant and AI agents</dt>
                  <dd className="text-muted-foreground">
                    Metered at about {s.ai_pricing.ai_markup}× the AI model’s cost, at least {formatMoney(s.ai_pricing.ai_assistant_message_from, cur)} per reply or run: ≈ {formatMoney(s.ai_pricing.ai_assistant_message_typical, cur)} per simple question, ≈ {formatMoney(s.ai_pricing.ai_agent_run_typical, cur)} per typical agent run. The charge is shown on every reply and run.
                  </dd>
                </div>
              )}
              {s.topup && (
                <div>
                  <dt className="font-medium">Minimum top-up</dt>
                  <dd className="text-muted-foreground">{formatMoney(s.topup.min, cur)} per online payment</dd>
                </div>
              )}
            </dl>
          </Card>
          <Tabs value={tab} onValueChange={setTab} id="billing-tabs" className="scroll-mt-20">
            <div className="-mx-1 overflow-x-auto px-1">
              <TabsList>
                <TabsTrigger value="transactions">Transactions</TabsTrigger>
                <TabsTrigger value="payments" data-testid="tab-payments">Payments</TabsTrigger>
                <TabsTrigger value="invoices" data-testid="tab-invoices">Invoices</TabsTrigger>
                <TabsTrigger value="statements" data-testid="tab-statements">Statements</TabsTrigger>
                <TabsTrigger value="details" data-testid="tab-billing-details">Billing details</TabsTrigger>
              </TabsList>
            </div>
            <TabsContent value="transactions">
              <Transactions scope={view} currency={cur} appName={filteredApp?.name} />
            </TabsContent>
            <TabsContent value="payments">
              <PaymentsCard scope={scope} currency={cur} />
            </TabsContent>
            <TabsContent value="invoices">
              <InvoicesCard orgId={orgKey} />
            </TabsContent>
            <TabsContent value="statements">
              <StatementsCard orgId={orgKey} />
            </TabsContent>
            <TabsContent value="details">
              <BillingDetailsCard orgId={orgKey} />
            </TabsContent>
          </Tabs>
          <TopUpDialog scope={scope} currency={cur} open={topUp} onOpenChange={setTopUp} />
          {options.data?.provider && (
            <PayDialog scope={scope} currency={cur} min={options.data.min} max={options.data.max} providers={options.data.providers} open={pay} onOpenChange={setPay} onNeedDetails={openDetails} />
          )}
          {threshold && <ThresholdDialog scope={scope} currency={cur} value={s.low_balance_threshold} open={threshold} onOpenChange={setThreshold} />}
        </div>
      )}
    </>
  )
}
