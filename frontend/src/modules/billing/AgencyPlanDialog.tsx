import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ArrowLeft, Building2, Minus, Plus, TriangleAlert } from 'lucide-react'
import { type AgencyPreview, billingApi, type BillingScope, bqk, type PlanOverview } from '@/api/billing'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { formatMoney } from '@/lib/money'

const formatDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })

const DONE: Record<string, string> = {
  start: 'You are on the Agency plan',
  switch: 'You are on the Agency plan',
  upgrade: 'Client workspaces added',
  schedule: 'Change scheduled for your renewal',
  keep: 'Scheduled change cancelled',
}

function agencyPrice(plan: PlanOverview, clients: number) {
  const c = plan.agency.catalogue
  return c.base_price + Math.max(0, clients - c.included_clients) * c.extra_client_price
}

/** Choose how many client workspaces, review what is charged now, and start or change the Agency plan. */
export function AgencyPlanDialog({ orgId, plan, open, onOpenChange, onAddCredit, gst }: {
  orgId: string
  plan: PlanOverview
  open: boolean
  onOpenChange: (o: boolean) => void
  onAddCredit: (() => void) | null
  gst: boolean
}) {
  const cat = plan.agency.catalogue
  const cur = plan.currency
  const start = plan.agency.scheduled_items?.clients ?? plan.agency.items?.clients ?? cat.included_clients
  const [clients, setClients] = useState(start)
  const [review, setReview] = useState<AgencyPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const qc = useQueryClient()
  const scope: BillingScope = { kind: 'org', id: orgId }
  const tax = cur === 'INR' && gst ? ' + GST' : ''
  const extra = Math.max(0, clients - cat.included_clients)
  const price = agencyPrice(plan, clients)
  const current = plan.plan === 'agency' && plan.status === 'active' ? plan.agency.items?.clients ?? null : null
  const unchanged = current === clients && !plan.agency.scheduled_items

  const set = (n: number) => {
    setReview(null)
    setClients(Math.max(cat.included_clients, Math.min(cat.max_clients, Math.round(n) || cat.included_clients)))
  }
  const close = (o: boolean) => {
    onOpenChange(o)
    if (!o) {
      setReview(null)
      setClients(start)
    }
  }
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const doReview = () => act(async () => setReview(await billingApi.previewAgency(scope, { clients })))
  const confirm = () =>
    act(async () => {
      if (!review) return
      await billingApi.setAgency(scope, { clients }, review.charge_now)
      await qc.invalidateQueries({ queryKey: bqk.all })
      toast.success(DONE[review.action] ?? 'Agency plan saved')
      close(false)
    })

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-xl" data-testid="agency-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Building2 className="size-5 text-primary" /> {current ? 'Change your Agency plan' : 'Agency plan'}
          </DialogTitle>
          <DialogDescription>Run every client's leads from one account. Each client gets their own workspace, and logins that only see their business.</DialogDescription>
        </DialogHeader>

        {!review ? (
          <div className="space-y-5">
            <div className="rounded-xl border p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-sm font-medium" id="agency-clients-label">
                    Client workspaces
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {cat.included_clients} included, then {formatMoney(cat.extra_client_price, cur)} per client. Plus your agency's own workspace.
                  </p>
                </div>
                <div className="flex items-center rounded-md border bg-background" role="group" aria-labelledby="agency-clients-label">
                  <button type="button" className="grid size-9 place-items-center text-muted-foreground hover:text-foreground disabled:opacity-40" onClick={() => set(clients - 1)} disabled={clients <= cat.included_clients} aria-label="Fewer clients">
                    <Minus className="size-4" />
                  </button>
                  <input
                    type="number"
                    inputMode="numeric"
                    min={cat.included_clients}
                    max={cat.max_clients}
                    value={clients}
                    onChange={(e) => set(Number(e.target.value))}
                    className="w-14 bg-transparent text-center text-base font-semibold tabular-nums outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none"
                    aria-label="Client workspaces"
                    data-testid="agency-clients"
                  />
                  <button type="button" className="grid size-9 place-items-center text-muted-foreground hover:text-foreground disabled:opacity-40" onClick={() => set(clients + 1)} disabled={clients >= cat.max_clients} aria-label="More clients">
                    <Plus className="size-4" />
                  </button>
                </div>
              </div>
              <input
                type="range"
                min={cat.included_clients}
                max={Math.max(50, Math.min(cat.max_clients, clients + 10))}
                value={clients}
                onChange={(e) => set(Number(e.target.value))}
                className="mt-4 w-full accent-primary"
                aria-label="Client workspaces"
              />
            </div>

            <dl className="space-y-2 rounded-xl bg-muted/50 p-4 text-sm">
              <div className="flex justify-between gap-3">
                <dt>Agency plan with {cat.included_clients} clients</dt>
                <dd className="tabular-nums">{formatMoney(cat.base_price, cur)}</dd>
              </div>
              {extra > 0 && (
                <div className="flex justify-between gap-3">
                  <dt>
                    {extra} more {extra === 1 ? 'client' : 'clients'} × {formatMoney(cat.extra_client_price, cur)}
                  </dt>
                  <dd className="tabular-nums">{formatMoney(extra * cat.extra_client_price, cur)}</dd>
                </div>
              )}
              <div className="flex items-baseline justify-between gap-3 border-t pt-2 font-semibold">
                <dt>Per month</dt>
                <dd className="text-lg tabular-nums" data-testid="agency-price">
                  {formatMoney(price, cur)}
                  <span className="text-xs font-normal text-muted-foreground">{tax}</span>
                </dd>
              </div>
            </dl>

            <div>
              <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">For every client</div>
              <ul className="grid gap-1.5 text-sm sm:grid-cols-2">
                {cat.per_client.map((x) => (
                  <li key={x.key} className="flex gap-2">
                    <span className="font-medium tabular-nums">{x.amount.toLocaleString()}</span> {x.label}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-xs text-muted-foreground">Everything in Pro is included, with 20% off usage. Client logins don't use your team seats.</p>
            </div>

            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button variant="outline" onClick={() => close(false)}>
                Cancel
              </Button>
              <Button onClick={doReview} loading={busy} disabled={unchanged} data-testid="agency-review">
                {unchanged ? 'This is your plan' : 'Review'}
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-4" data-testid="agency-review-panel">
            <div className="rounded-xl border p-4 text-sm">
              <div className="font-medium">
                Agency plan, {review.clients} clients: {formatMoney(review.price, cur)}/month{tax}
              </div>
              <p className="mt-1 text-muted-foreground">
                {review.action === 'start' && <>The first month is charged from your wallet now, then it renews monthly.</>}
                {review.action === 'switch' && (
                  <>
                    Starts now. The unused part of your {plan.name} plan ({formatMoney(review.credit, cur)}) is credited back first.
                  </>
                )}
                {review.action === 'upgrade' && <>The extra clients apply now. You pay the difference for the rest of this period; the full price from your renewal.</>}
                {review.action === 'schedule' && review.effective_at && (
                  <>Nothing is charged now. You keep your current plan until {formatDate(review.effective_at)}, then this applies.</>
                )}
                {review.action === 'keep' && <>This cancels the change scheduled for your renewal.</>}
                {review.action === 'none' && <>This is already your plan.</>}
              </p>
              <div className="mt-3 flex items-baseline justify-between border-t pt-3">
                <span>Charged now</span>
                <span className="text-lg font-semibold tabular-nums" data-testid="agency-charge-now">
                  {formatMoney(review.charge_now, cur)}
                </span>
              </div>
            </div>
            {review.over_limits.length > 0 && (
              <div className="flex gap-2 rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                <div>
                  You already use more than this plan allows: {review.over_limits.map((o) => `${o.used} ${o.label} (limit ${o.limit})`).join(', ')}. Nothing is removed, but
                  you can't add more until you're under the limit.
                </div>
              </div>
            )}
            {!review.enough && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">
                <span className="min-w-0 flex-1">
                  Your wallet has {formatMoney(review.available, cur)} available. Add credit first.
                </span>
                {onAddCredit && (
                  <Button size="sm" onClick={() => { close(false); onAddCredit() }}>
                    <Plus /> Add credit
                  </Button>
                )}
              </div>
            )}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
              <Button variant="ghost" onClick={() => setReview(null)}>
                <ArrowLeft /> Back
              </Button>
              <Button onClick={confirm} loading={busy} disabled={!review.enough || review.action === 'none'} data-testid="agency-confirm">
                {review.charge_now > 0 ? `Pay ${formatMoney(review.charge_now, cur)}` : review.action === 'schedule' ? 'Schedule change' : 'Confirm'}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
