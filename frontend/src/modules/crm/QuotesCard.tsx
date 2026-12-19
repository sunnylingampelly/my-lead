/** Quotations and UPI payment links on a deal: create and edit quotes (line items, discount, GST), send them
 * (email with the link, or copy it for WhatsApp), download the PDF, and track payments the buyer reports. */
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, Download, FileText, IndianRupee, Plus, Trash2 } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { quoteKey, quotesApi, type PaymentRequest, type Quote, type QuoteInput, type QuoteItem, type QuoteStatus } from '@/api/quotes'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Textarea } from '@/components/ui/form-controls'
import { DatePicker } from '@/components/ui/date-picker'
import { Badge } from '@/components/ui/misc'
import { downloadFile } from '@/lib/download'
import { formatDate, formatDateTime } from '@/lib/utils'
import type { ContactRef } from '@/types/crm'
import { OneOffEmailDialog } from './OneOffEmailDialog'
import { productName } from '@/lib/brand'

const QSTATUS: Record<QuoteStatus, { label: string; variant: 'secondary' | 'default' | 'success' | 'destructive' | 'warning' }> = {
  draft: { label: 'Draft', variant: 'secondary' },
  sent: { label: 'Sent', variant: 'default' },
  accepted: { label: 'Accepted', variant: 'success' },
  declined: { label: 'Declined', variant: 'destructive' },
  expired: { label: 'Expired', variant: 'warning' },
}
const PSTATUS: Record<PaymentRequest['status'], { label: string; variant: 'secondary' | 'warning' | 'success' | 'destructive' }> = {
  pending: { label: 'Waiting for payment', variant: 'secondary' },
  claimed: { label: 'Reported paid: check', variant: 'warning' },
  paid: { label: 'Paid', variant: 'success' },
  cancelled: { label: 'Cancelled', variant: 'destructive' },
}

const inr = (n: number, cur = 'INR') =>
  new Intl.NumberFormat(cur === 'INR' ? 'en-IN' : 'en-US', { style: 'currency', currency: cur, maximumFractionDigits: 2 }).format(n)

const copy = (text: string) => navigator.clipboard.writeText(text).then(() => toast.success('Link copied'), () => toast.error('Could not copy'))

export function QuotesCard({ appId, dealId, contact, writable, manage }: { appId: string; dealId: string; contact: ContactRef | null; writable: boolean; manage: boolean }) {
  const qc = useQueryClient()
  const api = quotesApi(appId)
  const q = useQuery({ queryKey: quoteKey(appId, dealId), queryFn: () => api.forDeal(dealId) })
  const [editing, setEditing] = useState<Quote | 'new' | null>(null)
  const [email, setEmail] = useState<{ subject: string; body: string } | null>(null)
  const [paying, setPaying] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: quoteKey(appId, dealId) })

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn()
      await refresh()
      toast.success(ok)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  const send = async (quote: Quote) => {
    try {
      const r = await api.send(quote.id)
      await refresh()
      if (contact?.email) setEmail(r.email)
      else {
        await copy(r.quote.public_url)
        toast.success('Quote is live. The link is copied: share it on WhatsApp or email.')
      }
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }

  const upi = q.data?.settings.upi_id
  return (
    <Card data-testid="deal-quotes">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle>Quotes and payments</CardTitle>
        {writable && (
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => setPaying(true)} data-testid="payment-new">
              <IndianRupee /> Payment link
            </Button>
            <Button size="sm" onClick={() => setEditing('new')} data-testid="quote-new">
              <Plus /> Quote
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {q.isLoading ? <LoadingRows rows={2} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
          <>
            {q.data!.quotes.length === 0 && q.data!.payment_requests.length === 0 && (
              <p className="text-sm text-muted-foreground">
                No quotes yet. Create one with line items and GST; the buyer can view, download and accept it online.
              </p>
            )}
            {q.data!.quotes.length > 0 && (
              <ul className="divide-y rounded-md border" data-testid="quotes">
                {q.data!.quotes.map((x) => (
                  <li key={x.id} className="flex flex-wrap items-center gap-2 p-3 text-sm">
                    <FileText className="size-4 text-muted-foreground" />
                    <span className="font-medium">{x.number}</span>
                    <Badge variant={QSTATUS[x.status].variant}>{QSTATUS[x.status].label}</Badge>
                    <span className="text-muted-foreground">{inr(x.total, x.currency)}</span>
                    <span className="text-xs text-muted-foreground">
                      {x.accepted_at
                        ? `accepted by ${x.accepted_by} ${formatDate(x.accepted_at)}`
                        : x.declined_at
                          ? `declined ${formatDate(x.declined_at)}${x.decline_reason ? `: ${x.decline_reason}` : ''}`
                          : x.viewed_at
                            ? `opened ${formatDate(x.viewed_at)}`
                            : x.sent_at
                              ? `sent ${formatDate(x.sent_at)}`
                              : ''}
                    </span>
                    <div className="ml-auto flex flex-wrap gap-1">
                      {writable && ['draft', 'sent', 'expired'].includes(x.status) && (
                        <Button size="sm" variant="ghost" onClick={() => setEditing(x)}>Edit</Button>
                      )}
                      {writable && (x.status === 'draft' || x.status === 'expired') && (
                        <Button size="sm" onClick={() => send(x)} data-testid={`quote-send-${x.number}`}>Send</Button>
                      )}
                      {x.sent_at && x.status !== 'draft' && (
                        <Button size="sm" variant="ghost" onClick={() => copy(x.public_url)} title="Copy link">
                          <Copy />
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" title="Download PDF" onClick={() => downloadFile(api.pdfUrl(x.id), `quotation-${x.number}.pdf`).catch((e) => toast.error(errorMessage(e)))}>
                        <Download />
                      </Button>
                      {writable && ['accepted', 'declined', 'expired'].includes(x.status) && (
                        <Button size="sm" variant="ghost" onClick={() => run(() => api.duplicate(x.id), 'Copied as a new draft')}>Duplicate</Button>
                      )}
                      {writable && x.status === 'draft' && !x.sent_at && (
                        <Button size="sm" variant="ghost" title="Delete" onClick={() => run(() => api.remove(x.id), 'Quote deleted')}>
                          <Trash2 />
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {q.data!.payment_requests.length > 0 && (
              <ul className="divide-y rounded-md border" data-testid="payment-requests">
                {q.data!.payment_requests.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center gap-2 p-3 text-sm">
                    <IndianRupee className="size-4 text-muted-foreground" />
                    <span className="font-medium">{inr(p.amount)}</span>
                    <Badge variant={PSTATUS[p.status].variant}>{PSTATUS[p.status].label}</Badge>
                    <span className="text-xs text-muted-foreground">
                      {p.note}
                      {p.reference && ` · UTR ${p.reference}`}
                      {p.paid_at && ` · confirmed ${formatDateTime(p.paid_at)}${p.confirmed_by_name ? ` by ${p.confirmed_by_name}` : ''}`}
                    </span>
                    <div className="ml-auto flex gap-1">
                      {(p.status === 'pending' || p.status === 'claimed') && (
                        <Button size="sm" variant="ghost" onClick={() => copy(p.url)} title="Copy payment link">
                          <Copy />
                        </Button>
                      )}
                      {writable && p.status === 'claimed' && (
                        <>
                          <Button size="sm" onClick={() => run(() => api.paymentAction(p.id, 'confirm'), 'Payment confirmed')} data-testid="payment-confirm">
                            Confirm received
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => run(() => api.paymentAction(p.id, 'reject'), 'Marked as not received')}>Not received</Button>
                        </>
                      )}
                      {writable && p.status === 'pending' && (
                        <>
                          {/* Paid straight to your UPI ID without entering the reference: confirm it once it's in your bank. */}
                          <Button size="sm" variant="outline" title="The money is in your bank account" onClick={() => run(() => api.paymentAction(p.id, 'confirm'), 'Payment confirmed')} data-testid="payment-mark-paid">
                            Mark as paid
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => run(() => api.paymentAction(p.id, 'cancel'), 'Payment link cancelled')}>Cancel</Button>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {!upi && (
              <p className="text-xs text-muted-foreground">
                Add your UPI ID and business details in{' '}
                {manage ? <Link className="text-primary underline" to={`/apps/${appId}/crm/settings?tab=quotes`}>CRM settings › Quotes</Link> : 'CRM settings › Quotes (ask an admin)'}{' '}
                to take payments. Buyers pay you directly by UPI; {productName()} never holds the money.
              </p>
            )}
          </>
        )}
      </CardContent>
      {editing && q.data && (
        <QuoteEditor appId={appId} dealId={dealId} quote={editing === 'new' ? null : editing} defaultTax={q.data.settings.default_tax_pct} onClose={() => setEditing(null)} onSaved={refresh} />
      )}
      {paying && <PaymentDialog appId={appId} dealId={dealId} onClose={() => setPaying(false)} onSaved={refresh} />}
      {contact && (
        <OneOffEmailDialog
          appId={appId}
          contact={contact}
          dealId={dealId}
          open={!!email}
          onOpenChange={(o) => !o && setEmail(null)}
          initialSubject={email?.subject ?? ''}
          initialBody={email?.body ?? ''}
        />
      )}
    </Card>
  )
}

function blankItem(tax: number): QuoteItem {
  return { name: '', quantity: 1, unit_price: 0, discount_pct: 0, tax_pct: tax }
}

function QuoteEditor({ appId, dealId, quote, defaultTax, onClose, onSaved }: { appId: string; dealId: string; quote: Quote | null; defaultTax: number; onClose: () => void; onSaved: () => Promise<unknown> }) {
  const api = quotesApi(appId)
  const [title, setTitle] = useState(quote?.title ?? '')
  const [items, setItems] = useState<QuoteItem[]>(quote?.items.length ? quote.items.map((i) => ({ ...i })) : [blankItem(defaultTax)])
  const [buyer, setBuyer] = useState(quote?.buyer ?? {})
  const [notes, setNotes] = useState(quote?.notes ?? '')
  const [terms, setTerms] = useState(quote?.terms ?? '')
  const [validUntil, setValidUntil] = useState(quote?.valid_until ?? '')
  const [busy, setBusy] = useState(false)

  const totals = useMemo(() => {
    let sub = 0
    let disc = 0
    let tax = 0
    for (const it of items) {
      const gross = (Number(it.quantity) || 0) * (Number(it.unit_price) || 0)
      const d = (gross * (Number(it.discount_pct) || 0)) / 100
      sub += gross
      disc += d
      tax += ((gross - d) * (Number(it.tax_pct) || 0)) / 100
    }
    return { sub, disc, tax, total: sub - disc + tax }
  }, [items])

  const setItem = (i: number, p: Partial<QuoteItem>) => setItems((xs) => xs.map((x, n) => (n === i ? { ...x, ...p } : x)))
  const save = async () => {
    setBusy(true)
    const body: QuoteInput = {
      title: title.trim() || undefined,
      items: items.filter((i) => i.name.trim()).map((i) => ({ ...i, quantity: Number(i.quantity) || 1, unit_price: Number(i.unit_price) || 0, discount_pct: Number(i.discount_pct) || 0, tax_pct: Number(i.tax_pct) || 0 })),
      buyer,
      notes: notes || null,
      terms: terms || null,
      ...(quote ? { valid_until: validUntil || null } : {}),
    }
    try {
      if (quote) await api.update(quote.id, body)
      else await api.create(dealId, body)
      await onSaved()
      toast.success(quote ? (quote.status === 'sent' ? 'Saved as a new revision: send it again' : 'Quote saved') : 'Quote created')
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const num = (v: string) => (v === '' ? 0 : Number(v))
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{quote ? `Edit ${quote.number}` : 'New quote'}</DialogTitle>
          <DialogDescription>{quote?.status === 'sent' ? 'This quote was sent. Saving makes a new revision to send again.' : 'Line items, discounts and GST. Totals update as you type.'}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <Field label="Title" htmlFor="q-title">
            <Input id="q-title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Defaults to the deal title" />
          </Field>
          <div className="space-y-2" data-testid="quote-items">
            <div className="hidden grid-cols-[1fr_70px_110px_70px_70px_32px] gap-2 text-xs text-muted-foreground sm:grid">
              <span>Item</span><span>Qty</span><span>Rate</span><span>Disc. %</span><span>GST %</span><span />
            </div>
            {items.map((it, i) => (
              <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_70px_110px_70px_70px_32px]">
                <div className="col-span-2 space-y-1 sm:col-span-1">
                  <Input aria-label={`Item ${i + 1}`} maxLength={200} value={it.name} onChange={(e) => setItem(i, { name: e.target.value })} placeholder="Product or service" />
                  <Input aria-label={`Item ${i + 1} description`} maxLength={1000} value={it.description ?? ''} onChange={(e) => setItem(i, { description: e.target.value })} placeholder="Description (optional)" className="h-8 text-xs" />
                </div>
                <Input aria-label="Quantity" type="number" min={0} step="any" value={it.quantity} onChange={(e) => setItem(i, { quantity: num(e.target.value) })} />
                <Input aria-label="Rate" type="number" min={0} step="any" value={it.unit_price} onChange={(e) => setItem(i, { unit_price: num(e.target.value) })} />
                <Input aria-label="Discount %" type="number" min={0} max={100} step="any" value={it.discount_pct ?? 0} onChange={(e) => setItem(i, { discount_pct: num(e.target.value) })} />
                <Input aria-label="GST %" type="number" min={0} max={100} step="any" value={it.tax_pct ?? 0} onChange={(e) => setItem(i, { tax_pct: num(e.target.value) })} />
                <Button variant="ghost" size="sm" aria-label="Remove item" disabled={items.length === 1} onClick={() => setItems((xs) => xs.filter((_, n) => n !== i))}>
                  <Trash2 />
                </Button>
              </div>
            ))}
            <Button variant="outline" size="sm" onClick={() => setItems((xs) => [...xs, blankItem(defaultTax)])}>
              <Plus /> Add item
            </Button>
          </div>
          <div className="ml-auto w-full max-w-xs space-y-1 text-sm" data-testid="quote-totals">
            <div className="flex justify-between"><span className="text-muted-foreground">Subtotal</span><span>{inr(totals.sub)}</span></div>
            {totals.disc > 0 && <div className="flex justify-between"><span className="text-muted-foreground">Discount</span><span>−{inr(totals.disc)}</span></div>}
            <div className="flex justify-between"><span className="text-muted-foreground">GST</span><span>{inr(totals.tax)}</span></div>
            <div className="flex justify-between border-t pt-1 font-semibold"><span>Total</span><span>{inr(totals.total)}</span></div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Buyer name" htmlFor="q-bname"><Input id="q-bname" value={buyer.name ?? ''} onChange={(e) => setBuyer({ ...buyer, name: e.target.value })} /></Field>
            <Field label="Company" htmlFor="q-bco"><Input id="q-bco" value={buyer.company ?? ''} onChange={(e) => setBuyer({ ...buyer, company: e.target.value })} /></Field>
            <Field label="Buyer GSTIN (optional)" htmlFor="q-bgst"><Input id="q-bgst" maxLength={15} value={buyer.gstin ?? ''} onChange={(e) => setBuyer({ ...buyer, gstin: e.target.value.toUpperCase() })} /></Field>
            <Field label="Address" htmlFor="q-baddr"><Input id="q-baddr" maxLength={500} value={buyer.address ?? ''} onChange={(e) => setBuyer({ ...buyer, address: e.target.value })} /></Field>
            {quote && (
              <Field label="Valid until" htmlFor="q-valid"><DatePicker id="q-valid" value={validUntil ?? ''} onChange={setValidUntil} placeholder="No date" /></Field>
            )}
          </div>
          <Field label="Notes (shown on the quote)" htmlFor="q-notes"><Textarea id="q-notes" rows={2} maxLength={5000} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
          <Field label="Terms and conditions" htmlFor="q-terms"><Textarea id="q-terms" rows={3} maxLength={5000} value={terms} onChange={(e) => setTerms(e.target.value)} /></Field>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={busy} disabled={!items.some((i) => i.name.trim())} onClick={save} data-testid="quote-save">Save quote</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function PaymentDialog({ appId, dealId, onClose, onSaved }: { appId: string; dealId: string; onClose: () => void; onSaved: () => Promise<unknown> }) {
  const [amount, setAmount] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const p = await quotesApi(appId).createPayment(dealId, Number(amount), note)
      await onSaved()
      await copy(p.url)
      toast.success('Payment link created and copied: share it on WhatsApp or email')
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>UPI payment link</DialogTitle>
          <DialogDescription>The buyer pays your UPI ID by QR or their UPI app, then enters the reference. You confirm it here once it's in your bank account.</DialogDescription>
        </DialogHeader>
        <Field label="Amount (₹)" htmlFor="pr-amount">
          <Input id="pr-amount" type="number" min={1} step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </Field>
        <Field label="What it's for" htmlFor="pr-note">
          <Input id="pr-note" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Advance for rooftop solar" />
        </Field>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={busy} disabled={!(Number(amount) > 0)} onClick={save} data-testid="payment-save">Create link</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
