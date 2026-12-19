import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Building2, FileText, Send, X } from 'lucide-react'
import { agencyApi, type ClientRow, type ClientTransfer } from '@/api/agency'
import { errorMessage } from '@/api/client'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { formatMoney } from '@/lib/money'
import { formatDateTime } from '@/lib/utils'

const validEmail = (v: string) => /^\S+@\S+\.\S+$/.test(v.trim())

function lastMonths(n: number) {
  const out: { value: string; label: string }[] = []
  const d = new Date()
  d.setUTCDate(1)
  for (let i = 0; i < n; i++) {
    out.push({ value: d.toISOString().slice(0, 7), label: d.toLocaleDateString(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' }) })
    d.setUTCMonth(d.getUTCMonth() - 1)
  }
  return out
}

/** A pending move: who it went to, when the link expires, and a way to cancel it. */
function PendingTransfer({ t, onCancel, busy }: { t: ClientTransfer; onCancel: () => void; busy: boolean }) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-lg border bg-muted/40 p-3 text-sm">
      <div>
        <p>
          Waiting for <strong>{t.email}</strong> to accept.
        </p>
        <p className="text-xs text-muted-foreground">The link works until {formatDateTime(t.expires_at)}.</p>
      </div>
      <Button variant="outline" size="sm" onClick={onCancel} loading={busy}>
        <X /> Cancel
      </Button>
    </div>
  )
}

/** The agency hands a client workspace over to the client's own account. */
export function HandoverDialog({ orgId, client, onClose }: { orgId: string; client: ClientRow | null; onClose: () => void }) {
  return (
    <Dialog open={!!client} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">{client && <HandoverForm key={client.id} orgId={orgId} client={client} onClose={onClose} />}</DialogContent>
    </Dialog>
  )
}

function HandoverForm({ orgId, client, onClose }: { orgId: string; client: ClientRow; onClose: () => void }) {
  const qc = useQueryClient()
  const key = ['agency', orgId, 'handover', client.id]
  const q = useQuery({ queryKey: key, queryFn: () => agencyApi.handover(orgId, client.id) })
  const [email, setEmail] = useState(client.client_contact_email ?? '')
  const [busy, setBusy] = useState(false)
  const pending = q.data?.transfer

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: key })
      toast.success(done)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Hand {client.name} over</DialogTitle>
        <DialogDescription>
          The client takes this workspace into an account of their own, with every contact, deal, conversation, form and setting. Your team and your agency
          lose access. Your wallet history for it stays with you.
        </DialogDescription>
      </DialogHeader>
      {pending ? (
        <PendingTransfer t={pending} busy={busy} onCancel={() => void run(() => agencyApi.cancelHandover(orgId, client.id), 'Hand-over cancelled')} />
      ) : (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (validEmail(email)) void run(() => agencyApi.startHandover(orgId, client.id, email.trim()), `We emailed ${email.trim()} a link to accept`)
          }}
        >
          <Field
            label="Client's email"
            htmlFor="handover-email"
            hint="They sign in (or create an account) with this address to accept. The link works for 14 days."
            error={email.trim() && !validEmail(email) ? 'Enter a valid email address.' : undefined}
          >
            <Input id="handover-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Close
            </Button>
            <Button type="submit" loading={busy} disabled={!validEmail(email)}>
              <Send /> Send hand-over link
            </Button>
          </DialogFooter>
        </form>
      )}
    </>
  )
}

/** "Bill client": the month's usage plus markup, and the retainer, become a quote in the agency's own workspace. */
export function BillClientDialog({ orgId, client, currency, onClose }: { orgId: string; client: ClientRow | null; currency: string; onClose: () => void }) {
  return (
    <Dialog open={!!client} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">{client && <BillForm key={client.id} orgId={orgId} client={client} currency={currency} onClose={onClose} />}</DialogContent>
    </Dialog>
  )
}

function BillForm({ orgId, client, currency, onClose }: { orgId: string; client: ClientRow; currency: string; onClose: () => void }) {
  const navigate = useNavigate()
  const months = useMemo(() => lastMonths(12), [])
  // Last month by default: that is the one finished and ready to bill.
  const [month, setMonth] = useState(months[1]?.value ?? months[0]!.value)
  const [busy, setBusy] = useState(false)
  const markup = client.markup_pct ?? 0
  const retainer = client.retainer_amount ?? 0

  const bill = async () => {
    setBusy(true)
    try {
      const r = await agencyApi.bill(orgId, client.id, month)
      toast.success(`Quote ${r.quote.number} is ready. Check it and send it from the deal.`)
      onClose()
      navigate(`/apps/${r.application_id}/crm/deals/${r.deal_id}`)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Bill {client.client_company || client.name}</DialogTitle>
        <DialogDescription>
          Makes a quote in your agency's own workspace: this month's usage at cost plus your {markup}% markup
          {retainer > 0 ? `, and your ${formatMoney(retainer, currency)} retainer` : ''}. It carries your UPI ID and goes to {client.client_contact_email || 'the client'}. The client pays you directly.
        </DialogDescription>
      </DialogHeader>
      <Field label="Month" htmlFor="bill-month" hint="Change the markup and retainer from Edit.">
        <Select id="bill-month" value={month} onChange={(e) => setMonth(e.target.value)}>
          {months.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </Select>
      </Field>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={() => void bill()} loading={busy} disabled={!client.client_contact_email}>
          <FileText /> Make quote
        </Button>
      </DialogFooter>
      {!client.client_contact_email && <p className="text-sm text-destructive">Add the client's email from Edit first: the quote is sent there.</p>}
    </>
  )
}

/** In a business's workspace settings: the owner invites an agency to run this workspace. */
export function AgencyInviteCard({ orgId, appId, appName }: { orgId: string; appId: string; appName: string }) {
  const qc = useQueryClient()
  const key = ['agency-invite', appId]
  const q = useQuery({ queryKey: key, queryFn: () => agencyApi.agencyInvite(orgId, appId) })
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = q.data?.transfer

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: key })
      setEmail('')
      toast.success(done)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="max-w-2xl">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Building2 className="size-4" /> Let an agency run this workspace
        </CardTitle>
        <CardDescription>
          {appName} moves into your agency's account as one of its clients, with everything in it. You keep a client login to see your leads, inbox, bookings and
          reports, and the agency pays for usage from its wallet.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {pending ? (
          <PendingTransfer t={pending} busy={busy} onCancel={() => void run(() => agencyApi.cancelAgencyInvite(orgId, appId), 'Invitation cancelled')} />
        ) : (
          <form
            className="flex flex-col gap-3 sm:flex-row sm:items-end"
            onSubmit={(e) => {
              e.preventDefault()
              if (validEmail(email)) void run(() => agencyApi.startAgencyInvite(orgId, appId, email.trim()), `We emailed ${email.trim()} a link to accept`)
            }}
          >
            <Field label="Your agency contact's email" htmlFor="agency-email" hint="An owner or admin of an agency on the Agency plan." className="flex-1">
              <Input id="agency-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Button type="submit" loading={busy} disabled={!validEmail(email)}>
              <Send /> Invite agency
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  )
}
