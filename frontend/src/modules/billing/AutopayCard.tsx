/** UPI AutoPay: a UPI mandate that tops up the wallet for a Pro renewal the wallet can't cover and when the balance
 * falls below a chosen level. The customer approves it in their UPI app on Cashfree's page; every debit is announced
 * by their UPI app a day before and comes with an invoice or receipt. */
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { RefreshCw, Repeat } from 'lucide-react'
import { type AutopayOverview, type AutopaySettings, billingApi } from '@/api/billing'
import { errorMessage } from '@/api/client'
import { Checkbox } from '@/components/audience'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatMoney } from '@/lib/money'

const STATUS: Record<string, { label: string; variant: 'success' | 'warning' | 'secondary' }> = {
  active: { label: 'On', variant: 'success' },
  pending: { label: 'Waiting for approval', variant: 'warning' },
  on_hold: { label: 'On hold', variant: 'warning' },
}
const PURPOSE: Record<string, string> = { renewal: 'Pro renewal', recharge: 'Recharge' }

export function AutopayCard({ orgId, canManage }: { orgId: string; canManage: boolean }) {
  const key = ['billing', 'autopay', orgId]
  const qc = useQueryClient()
  const q = useQuery({ queryKey: key, queryFn: () => billingApi.autopay(orgId) })
  const [params, setParams] = useSearchParams()
  const [editing, setEditing] = useState<'setup' | 'settings' | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const [busy, setBusy] = useState(false)
  const back = params.get('autopay')

  // Back from Cashfree's approval page: ask Cashfree now.
  useEffect(() => {
    if (!back) return
    billingApi
      .confirmAutopay(orgId, back)
      .then((m) => {
        if (m.status === 'active') toast.success('UPI AutoPay is on')
        else if (m.status === 'pending') toast.info('Waiting for your bank to confirm the mandate. This can take a few minutes.')
        else toast.error('The UPI AutoPay mandate was not approved')
        qc.invalidateQueries({ queryKey: key })
      })
      .catch((e) => toast.error(errorMessage(e)))
      .finally(() => {
        const next = new URLSearchParams(params)
        next.delete('autopay')
        setParams(next, { replace: true })
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [back])

  const d = q.data
  if (!d || (!d.available && !d.mandate)) return null
  const m = d.mandate
  const refresh = async () => {
    if (!m) return
    setBusy(true)
    try {
      await billingApi.confirmAutopay(orgId, m.id)
      await qc.invalidateQueries({ queryKey: key })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const cancel = async () => {
    setBusy(true)
    try {
      await billingApi.cancelAutopay(orgId)
      toast.success('UPI AutoPay turned off')
      setCancelling(false)
      await qc.invalidateQueries({ queryKey: key })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const st = m ? (STATUS[m.status] ?? { label: m.status, variant: 'secondary' as const }) : null

  return (
    <Card data-testid="autopay-card">
      <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0">
        <div>
          <CardTitle className="flex items-center gap-2">
            <Repeat className="size-4" /> UPI AutoPay
            {st && (
              <Badge variant={st.variant} data-testid="autopay-status">
                {st.label}
              </Badge>
            )}
          </CardTitle>
          <CardDescription>
            Never run out of credit. Approve once in your UPI app; your UPI app tells you a day before each debit, and every debit comes with {d.gst ? 'a GST invoice' : 'a receipt'}.
          </CardDescription>
        </div>
        {canManage && !m && (
          <Button onClick={() => setEditing('setup')} data-testid="autopay-setup">
            Set up UPI AutoPay
          </Button>
        )}
      </CardHeader>
      {m && (
        <CardContent className="space-y-3 text-sm">
          {m.status === 'pending' && (
            <p className="text-muted-foreground">Approve the mandate in your UPI app. If you have already approved it, your bank may take a few minutes to confirm.</p>
          )}
          {m.status === 'on_hold' && <p className="text-warning-strong">The mandate is paused in your UPI app or by your bank. Resume it there to keep AutoPay working.</p>}
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <dt className="text-xs text-muted-foreground">Limit per debit</dt>
              <dd className="font-medium">{formatMoney(m.max_amount, m.currency)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Pro renewal</dt>
              <dd className="font-medium">{m.auto_renew ? 'Covered automatically' : 'Off'}</dd>
            </div>
            <div className="col-span-2">
              <dt className="text-xs text-muted-foreground">Recharge</dt>
              <dd className="font-medium">
                {m.auto_recharge && m.recharge_amount != null && m.recharge_below != null
                  ? `Add ${formatMoney(m.recharge_amount, m.currency)}${d.gst ? ' + GST' : ''} when the balance is below ${formatMoney(m.recharge_below, m.currency)}`
                  : 'Off'}
              </dd>
            </div>
          </dl>
          {m.upi_handle && <p className="text-xs text-muted-foreground">Paying from {m.upi_handle}</p>}
          {d.pending_charge && (
            <p className="rounded-md border bg-muted/40 px-3 py-2 text-xs" data-testid="autopay-pending">
              {PURPOSE[d.pending_charge.purpose ?? ''] ?? 'Top-up'}: {formatMoney(d.pending_charge.gross, d.currency)} will be debited on {d.pending_charge.scheduled_for}.
            </p>
          )}
          {d.recent_charges.filter((c) => c.status !== 'pending').length > 0 && (
            <ul className="space-y-1 text-xs text-muted-foreground">
              {d.recent_charges
                .filter((c) => c.status !== 'pending')
                .map((c) => (
                  <li key={c.payment_id}>
                    {new Date(c.created_at).toLocaleDateString()} · {PURPOSE[c.purpose ?? ''] ?? 'Top-up'} · {formatMoney(c.gross, d.currency)} ·{' '}
                    <span className={c.status === 'paid' ? 'text-success' : 'text-destructive'}>{c.status === 'paid' ? 'Paid' : 'Failed'}</span>
                  </li>
                ))}
            </ul>
          )}
          {canManage && (
            <div className="flex flex-wrap gap-2">
              {m.status === 'pending' ? (
                <Button size="sm" variant="outline" onClick={refresh} loading={busy}>
                  <RefreshCw /> Check status
                </Button>
              ) : (
                <Button size="sm" variant="outline" onClick={() => setEditing('settings')} data-testid="autopay-edit">
                  Change settings
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => setCancelling(true)} data-testid="autopay-cancel">
                Turn off
              </Button>
            </div>
          )}
        </CardContent>
      )}
      {editing && <AutopayDialog orgId={orgId} overview={d} mode={editing} onClose={() => setEditing(null)} onSaved={() => qc.invalidateQueries({ queryKey: key })} />}
      <ConfirmDialog
        open={cancelling}
        onOpenChange={(o) => !o && setCancelling(false)}
        title="Turn off UPI AutoPay?"
        description="The UPI mandate is cancelled and no more debits are taken. A debit already announced by your UPI app may still go through. Add credit by hand from then on."
        confirmLabel="Turn off"
        destructive
        loading={busy}
        onConfirm={cancel}
      />
    </Card>
  )
}

function AutopayDialog({ orgId, overview, mode, onClose, onSaved }: { orgId: string; overview: AutopayOverview; mode: 'setup' | 'settings'; onClose: () => void; onSaved: () => void }) {
  const m = overview.mandate
  const [phone, setPhone] = useState('')
  const [limit, setLimit] = useState(String(m?.max_amount ?? overview.max_limit))
  const [renew, setRenew] = useState(m?.auto_renew ?? true)
  const [recharge, setRecharge] = useState(m?.auto_recharge ?? false)
  const [below, setBelow] = useState(String(m?.recharge_below ?? 500))
  const [amount, setAmount] = useState(String(m?.recharge_amount ?? 2000))
  const [busy, setBusy] = useState(false)
  const cur = overview.currency
  const limitNum = Number(limit) || 0
  const tooSmallForRenewal = renew && limitNum < overview.pro_renewal_gross
  const settings = (): AutopaySettings => ({
    auto_renew: renew,
    auto_recharge: recharge,
    recharge_below: recharge ? below : null,
    recharge_amount: recharge ? amount : null,
  })
  const save = async () => {
    setBusy(true)
    try {
      if (mode === 'setup') {
        const r = await billingApi.setupAutopay(orgId, { ...settings(), max_amount: limit, phone })
        window.location.assign(r.checkout_url) // Cashfree's page: approve the mandate in a UPI app
        return
      }
      await billingApi.updateAutopay(orgId, settings())
      toast.success('UPI AutoPay updated')
      onSaved()
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg" data-testid="autopay-dialog">
        <DialogHeader>
          <DialogTitle>{mode === 'setup' ? 'Set up UPI AutoPay' : 'UPI AutoPay settings'}</DialogTitle>
          <DialogDescription>Choose when Lead Orbit may top up your wallet.{overview.gst ? ' GST is added to each top-up.' : ''}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          {mode === 'setup' && (
            <>
              <Field label="Mobile number linked to your UPI app" htmlFor="autopay-phone">
                <Input id="autopay-phone" inputMode="tel" placeholder="98765 43210" value={phone} onChange={(e) => setPhone(e.target.value)} />
              </Field>
              <Field
                label={`Limit per debit (${cur}${overview.gst ? ', including GST' : ''})`}
                htmlFor="autopay-limit"
                hint={`Between ${formatMoney(overview.min_topup, cur)} and ${formatMoney(overview.max_limit, cur)}. Lead Orbit never debits more than this at once.`}
              >
                <Input id="autopay-limit" type="number" min={overview.min_topup} max={overview.max_limit} value={limit} onChange={(e) => setLimit(e.target.value)} />
              </Field>
            </>
          )}
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={renew} onChange={(e) => setRenew(e.target.checked)} data-testid="autopay-renew" />
            <span>
              <span className="font-medium">Cover my Pro renewal</span>
              <span className="block text-xs text-muted-foreground">
                A few days before Pro renews, if the wallet can’t cover it, the missing amount is added (Pro is {formatMoney(overview.pro_renewal_gross, cur)} a month{overview.gst ? ' with GST' : ''}).
              </span>
              {tooSmallForRenewal && <span className="block text-xs text-warning-strong">Your limit is below the Pro renewal, so only part of it can be covered.</span>}
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={recharge} onChange={(e) => setRecharge(e.target.checked)} data-testid="autopay-recharge" />
            <span className="font-medium">Recharge when my balance runs low</span>
          </label>
          {recharge && (
            <div className="grid grid-cols-2 gap-3 pl-6">
              <Field label={`When the balance is below (${cur})`} htmlFor="autopay-below">
                <Input id="autopay-below" type="number" min={0} value={below} onChange={(e) => setBelow(e.target.value)} />
              </Field>
              <Field label={`Add (${cur}${overview.gst ? ', plus GST' : ''})`} htmlFor="autopay-amount">
                <Input id="autopay-amount" type="number" min={overview.min_topup} value={amount} onChange={(e) => setAmount(e.target.value)} />
              </Field>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} loading={busy} disabled={!renew && !recharge} data-testid="autopay-save">
            {mode === 'setup' ? 'Continue to approve in UPI app' : 'Save'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
