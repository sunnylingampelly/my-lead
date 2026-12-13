/** Super admins: every wallet top-up across organizations, with totals, a daily chart, filters and one payment's story. */
import { useEffect, useState } from 'react'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip as ChartTooltip, XAxis, YAxis } from 'recharts'
import { BadgeIndianRupee, CheckCircle2, CreditCard, Download, Mail, Receipt, RefreshCw, Search, TrendingUp, Undo2 } from 'lucide-react'
import { adminApi, type AdminPayment, type AdminPaymentDetail, type MoneyTotals, type PaymentFilters, type PaymentRefund } from '@/api/admin'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { DatePicker } from '@/components/ui/date-picker'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Sheet } from '@/components/ui/sheet'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Checkbox, Pagination, StatCard } from '@/components/audience'
import { downloadFile } from '@/lib/download'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { formatMoney } from '@/lib/money'

const PAGE_SIZE = 25

const PAYMENT_STATUS: Record<string, { label: string; variant: 'success' | 'warning' | 'destructive' | 'outline' }> = {
  paid: { label: 'Paid', variant: 'success' },
  pending: { label: 'Pending', variant: 'warning' },
  failed: { label: 'Failed', variant: 'destructive' },
  expired: { label: 'Expired', variant: 'outline' },
}

const REFUND_STATUS: Record<PaymentRefund['status'], { label: string; variant: 'success' | 'warning' | 'destructive' }> = {
  success: { label: 'Refunded', variant: 'success' },
  pending: { label: 'Refund pending', variant: 'warning' },
  failed: { label: 'Refund failed', variant: 'destructive' },
}

const TREATMENT: Record<string, string> = {
  intra_state: 'CGST + SGST (same state)',
  inter_state: 'IGST (other state)',
  export_lut: 'Export of services (zero-rated, LUT)',
  no_gst: 'No GST (receipt, not registered)',
}

/** "₹1,18,000.00 + $20.00": one figure per currency, never added together. */
function perCurrency(t: Record<string, MoneyTotals>, key: keyof MoneyTotals) {
  const parts = Object.entries(t)
    .filter(([, v]) => v[key])
    .map(([c, v]) => formatMoney(v[key], c))
  return parts.length ? parts.join(' + ') : '—'
}

function useDebounced(v: string) {
  const [d, setD] = useState(v)
  useEffect(() => {
    const t = window.setTimeout(() => setD(v), 300)
    return () => window.clearTimeout(t)
  }, [v])
  return d
}

function Summary({ days, setDays }: { days: number; setDays: (d: number) => void }) {
  const q = useQuery({ queryKey: ['admin', 'payments', 'summary', days], queryFn: () => adminApi.paymentsSummary(days), placeholderData: keepPreviousData })
  const currencies = Object.keys(q.data?.daily ?? {})
  const [cur, setCur] = useState<string | null>(null)
  const chartCur = cur && currencies.includes(cur) ? cur : (currencies.includes('INR') ? 'INR' : currencies[0])
  if (q.isLoading) return <Skeleton className="h-72 w-full" />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const s = q.data
  const attempts = s.counts.paid + s.counts.pending + s.counts.failed + s.counts.expired
  const series = chartCur ? s.daily[chartCur] : []
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard label="Collected this month" value={perCurrency(s.this_month, 'collected')} icon={BadgeIndianRupee} hint={`${Object.values(s.this_month).reduce((a, v) => a + v.count, 0)} payments, GST included`} />
        <StatCard label={`Collected, last ${days} days`} value={perCurrency(s.period, 'collected')} icon={TrendingUp} hint={`Credited to wallets: ${perCurrency(s.period, 'credited')}`} />
        <StatCard label={`GST collected, last ${days} days`} value={perCurrency(s.period, 'tax')} icon={Receipt} hint={`All time: ${perCurrency(s.all_time, 'tax')}`} />
        <StatCard
          label="Successful payments"
          value={s.success_rate === null ? '—' : `${s.success_rate}%`}
          icon={CheckCircle2}
          tone={s.success_rate !== null && s.success_rate >= 70 ? 'success' : s.success_rate === null ? 'default' : 'warning'}
          hint={`${s.counts.paid} of ${attempts} attempts · ${s.paying_organizations} paying orgs`}
        />
      </div>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
          <div>
            <CardTitle>Money collected per day</CardTitle>
            <CardDescription>
              Paid top-ups, GST included. All time: {perCurrency(s.all_time, 'collected')} from {Object.values(s.all_time).reduce((a, v) => a + v.count, 0)} payments.
            </CardDescription>
          </div>
          <div className="flex gap-2">
            {currencies.length > 1 && (
              <Select aria-label="Currency" value={chartCur} onChange={(e) => setCur(e.target.value)} className="w-24">
                {currencies.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </Select>
            )}
            <Select aria-label="Period" value={String(days)} onChange={(e) => setDays(Number(e.target.value))} className="w-36">
              <option value="7">Last 7 days</option>
              <option value="30">Last 30 days</option>
              <option value="90">Last 90 days</option>
              <option value="365">Last 12 months</option>
            </Select>
          </div>
        </CardHeader>
        <CardContent className="h-60">
          {series.some((d) => d.amount > 0) ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={series.map((d) => ({ ...d, label: new Date(d.date).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) }))}>
                <CartesianGrid vertical={false} strokeDasharray="3 3" className="stroke-border" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={24} />
                <YAxis tick={{ fontSize: 11 }} tickLine={false} axisLine={false} width={56} />
                <ChartTooltip
                  formatter={(v: number) => formatMoney(v, chartCur!)}
                  contentStyle={{ borderRadius: 8, fontSize: 12, background: 'hsl(var(--card))', border: '1px solid hsl(var(--border))' }}
                  cursor={{ fill: 'hsl(var(--muted))' }}
                />
                <Bar dataKey="amount" name="Collected" fill="hsl(var(--primary))" radius={[4, 4, 0, 0]} maxBarSize={18} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyState icon={TrendingUp} title="No payments in this period" description="Paid wallet top-ups show up here day by day." />
          )}
        </CardContent>
      </Card>
    </div>
  )
}

function Row({ label, children, mono }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-sm">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className={cn('min-w-0 text-right font-medium break-words', mono && 'font-mono text-xs')}>{children ?? '—'}</dd>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
      <dl className="divide-y">{children}</dl>
    </section>
  )
}

/** Refund all or part of a paid Cashfree top-up to the customer's payment method, with a reason. */
function RefundDialog({ p, onDone, onClose }: { p: AdminPaymentDetail; onDone: (d: AdminPaymentDetail) => void; onClose: () => void }) {
  const o = p.refund
  const [amount, setAmount] = useState(o.remaining.toFixed(2))
  const [reason, setReason] = useState('')
  const [negative, setNegative] = useState(false)
  const [busy, setBusy] = useState(false)
  const value = Number(amount)
  const valid = Number.isFinite(value) && value > 0 && value <= o.remaining + 1e-9
  // The wallet credit taken back: the taxable share (the last refund takes back exactly what is left).
  const take = valid ? (Math.abs(value - o.remaining) < 0.005 ? null : Math.round(value * o.credit_ratio * 100) / 100) : null
  const short = take !== null && o.refundable_balance !== null && take > o.refundable_balance
  return (
    <Dialog open onOpenChange={(x) => !x && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Refund to the customer</DialogTitle>
          <DialogDescription>
            {p.provider_name} sends the money back to the payment method used. The matching wallet credit is taken back from {p.organization}, and a {p.tax_amount ? 'credit note' : 'refund receipt'} is emailed to the customer once the refund succeeds.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <Field label={`Amount to refund (${p.currency}, at most ${formatMoney(o.remaining, p.currency)})`} htmlFor="refund-amount" hint={p.tax_amount ? 'Inclusive of GST, like the amount paid.' : undefined}>
            <Input id="refund-amount" type="number" inputMode="decimal" min="0.01" step="0.01" max={o.remaining} value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
          <Field label="Reason (shown to the customer and recorded in the audit log)" htmlFor="refund-reason">
            <Input id="refund-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={100} placeholder="e.g. Duplicate payment" />
          </Field>
          <dl className="divide-y rounded-lg border px-3 text-sm">
            <Row label="Wallet balance">{o.wallet_balance === null ? null : formatMoney(o.wallet_balance, p.currency)}</Row>
            <Row label="Unused paid credit (refundable)">{o.refundable_balance === null ? null : formatMoney(o.refundable_balance, p.currency)}</Row>
            {!!o.non_refundable_credit && <Row label="Welcome / trial credit (non-refundable)">{formatMoney(o.non_refundable_credit, p.currency)}</Row>}
            {take !== null && <Row label="Wallet credit taken back">{formatMoney(take, p.currency)}</Row>}
          </dl>
          {short && (
            <p className="rounded-md bg-warning-soft px-3 py-2 text-sm text-warning-strong">
              The wallet doesn&apos;t have enough unused paid credit for this refund. Refund less, or allow the balance to go negative.
            </p>
          )}
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={negative} onChange={(e) => setNegative(e.target.checked)} className="mt-0.5" />
            <span>Allow the wallet balance to go negative if it can&apos;t cover the credit taken back</span>
          </label>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            loading={busy}
            disabled={!valid || reason.trim().length < 3}
            data-testid="confirm-refund"
            onClick={async () => {
              setBusy(true)
              try {
                const r = await adminApi.refundPayment(p.id, { amount: value.toFixed(2), reason: reason.trim(), allow_negative_balance: negative })
                onDone(r.payment)
                const st = REFUND_STATUS[r.refund.status]
                toast.success(r.refund.status === 'success' ? `Refunded ${formatMoney(r.refund.amount, r.refund.currency)}` : `${st.label}: ${formatMoney(r.refund.amount, r.refund.currency)}`)
                onClose()
              } catch (e) {
                toast.error(errorMessage(e))
              } finally {
                setBusy(false)
              }
            }}
          >
            <Undo2 /> Refund {valid ? formatMoney(value, p.currency) : ''}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function PaymentDetail({ id, onClose }: { id: string | null; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['admin', 'payment', id], queryFn: () => adminApi.payment(id!), enabled: !!id })
  const [busy, setBusy] = useState<'sync' | 'resend' | string | null>(null)
  const [refunding, setRefunding] = useState(false)
  const p = q.data
  const st = p ? (PAYMENT_STATUS[p.status] ?? PAYMENT_STATUS.pending) : null
  const refresh = () => qc.invalidateQueries({ queryKey: ['admin', 'payments'] })
  return (
    <Sheet
      open={!!id}
      onOpenChange={(o) => !o && onClose()}
      title={p ? `${formatMoney(p.gross_amount, p.currency)} from ${p.organization}` : 'Payment'}
      description={p ? `Started ${formatDateTime(p.created_at)}` : undefined}
      className="max-w-lg"
      footer={
        p && (
          <div className="flex flex-wrap justify-end gap-2">
            {p.status !== 'paid' && (
              <Button
                variant="outline"
                loading={busy === 'sync'}
                onClick={async () => {
                  setBusy('sync')
                  try {
                    const r = await adminApi.syncPayment(p.id)
                    qc.setQueryData(['admin', 'payment', p.id], r.payment)
                    refresh()
                    toast.success(r.before === r.status ? `${r.provider} says it is still ${r.status}` : `Updated: ${r.before} → ${r.status}`)
                  } catch (e) {
                    toast.error(errorMessage(e))
                  } finally {
                    setBusy(null)
                  }
                }}
              >
                <RefreshCw /> Check with {p.provider_name}
              </Button>
            )}
            {p.refund?.can_refund && (
              <Button variant="outline" onClick={() => setRefunding(true)} data-testid="refund-payment">
                <Undo2 /> Refund
              </Button>
            )}
            {p.invoice && (
              <>
                <Button
                  variant="outline"
                  loading={busy === 'resend'}
                  onClick={async () => {
                    setBusy('resend')
                    try {
                      const r = await adminApi.resendInvoice(p.id)
                      toast.success(`Invoice ${r.invoice_number} emailed again${r.to ? ` to ${r.to}` : ''}`)
                      q.refetch()
                    } catch (e) {
                      toast.error(errorMessage(e))
                    } finally {
                      setBusy(null)
                    }
                  }}
                >
                  <Mail /> Resend receipt
                </Button>
                <Button onClick={() => downloadFile(adminApi.invoicePdfUrl(p.invoice!.id), `${p.invoice!.number}.pdf`)}>
                  <Download /> Invoice PDF
                </Button>
              </>
            )}
          </div>
        )
      }
    >
      {q.isLoading ? (
        <Skeleton className="h-96 w-full" />
      ) : q.isError || !p || !st ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="space-y-6" data-testid="payment-detail">
          <div className={cn('rounded-xl border p-5 text-center', p.status === 'paid' ? 'border-success-border bg-success-soft/40' : 'bg-muted/40')}>
            <Badge variant={st.variant}>{st.label}</Badge>
            <div className="mt-2 text-3xl font-bold tabular-nums">{formatMoney(p.gross_amount, p.currency)}</div>
            <div className="mt-1 text-sm text-muted-foreground">
              {formatMoney(p.amount, p.currency)} wallet credit{p.tax_amount ? ` + ${formatMoney(p.tax_amount, p.currency)} GST` : ''}
            </div>
            {p.failure_reason && <div className="mt-2 text-sm text-danger-strong">{p.failure_reason}</div>}
            {p.refunded_amount > 0 && <div className="mt-2 text-sm font-medium text-warning-strong">{formatMoney(p.refunded_amount, p.currency)} refunded</div>}
          </div>
          <Section title="Customer">
            <Row label="Organization">{p.organization}</Row>
            <Row label="Paid by">
              {p.paid_by.name ?? '—'}
              {p.paid_by.email && <div className="text-xs font-normal text-muted-foreground">{p.paid_by.email}</div>}
            </Row>
            {p.payer_contact && <Row label="Payer phone">{p.payer_contact}</Row>}
            <Row label="Billed to">{p.buyer?.legal_name}</Row>
            {p.buyer?.gstin && <Row label="GSTIN">{p.buyer.gstin}</Row>}
            {p.buyer?.trn && <Row label="TRN">{p.buyer.trn}</Row>}
            {p.buyer?.email && <Row label="Billing email">{p.buyer.email}</Row>}
          </Section>
          <Section title={p.provider_name}>
            <Row label="Paid with">{[p.method_label, p.method_detail].filter(Boolean).join(' · ') || null}</Row>
            {p.international && <Row label="International">Yes</Row>}
            <Row label="Payment ID" mono>
              {p.provider_payment_id}
            </Row>
            <Row label="Payment link ID" mono>
              {p.provider_ref}
            </Row>
            {p.razorpay_fee !== null && <Row label="Razorpay fee (incl. GST)">{formatMoney(p.razorpay_fee, 'INR')}</Row>}
            <Row label="Paid at">{p.paid_at ? formatDateTime(p.paid_at) : null}</Row>
            {p.synced_at && <Row label={`Last checked with ${p.provider_name}`}>{timeAgo(p.synced_at)}</Row>}
          </Section>
          <Section title="Tax">
            <Row label="Treatment">{p.tax.treatment ? (TREATMENT[p.tax.treatment] ?? p.tax.treatment) : null}</Row>
            <Row label="Place of supply">{p.tax.place_of_supply}</Row>
            {!!Number(p.tax.cgst) && <Row label="CGST">{formatMoney(p.tax.cgst, p.currency)}</Row>}
            {!!Number(p.tax.sgst) && <Row label="SGST / UTGST">{formatMoney(p.tax.sgst, p.currency)}</Row>}
            {!!Number(p.tax.igst) && <Row label="IGST">{formatMoney(p.tax.igst, p.currency)}</Row>}
          </Section>
          <Section title="Invoice and wallet">
            <Row label="Invoice">{p.invoice?.number}</Row>
            {p.invoice && <Row label="Receipt emailed">{p.invoice.emailed_at ? formatDateTime(p.invoice.emailed_at) : 'Not yet'}</Row>}
            <Row label="Wallet credit">{p.wallet_credit ? formatMoney(p.wallet_credit.amount, p.currency) : null}</Row>
            {p.wallet_credit && <Row label="Wallet balance after">{formatMoney(p.wallet_credit.balance_after, p.currency)}</Row>}
          </Section>
          {(p.refunds.length > 0 || (p.status === 'paid' && p.refund.blocked_reason)) && (
            <Section title="Refunds">
              {p.refunds.map((r) => {
                const rs = REFUND_STATUS[r.status]
                return (
                  <div key={r.id} className="space-y-1 py-2 text-sm" data-testid="refund-row">
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-medium tabular-nums">{formatMoney(r.amount, r.currency)}</span>
                      <Badge variant={rs.variant}>{rs.label}</Badge>
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {formatDateTime(r.created_at)} · {r.reason} · wallet −{formatMoney(r.wallet_amount, r.currency)}
                      {r.allow_negative && ' · negative balance allowed'}
                    </div>
                    {r.failure_reason && <div className="text-xs text-danger-strong">{r.failure_reason}</div>}
                    {r.arn && <div className="font-mono text-xs text-muted-foreground">ARN {r.arn}</div>}
                    <div className="flex flex-wrap gap-2 pt-1">
                      {r.document && (
                        <Button size="sm" variant="outline" onClick={() => downloadFile(adminApi.invoicePdfUrl(r.document!.id), `${r.document!.number}.pdf`)}>
                          <Download /> {r.document.label} {r.document.number}
                        </Button>
                      )}
                      {r.status === 'pending' && (
                        <Button
                          size="sm"
                          variant="outline"
                          loading={busy === r.id}
                          onClick={async () => {
                            setBusy(r.id)
                            try {
                              const out = await adminApi.syncRefund(r.id)
                              qc.setQueryData(['admin', 'payment', p.id], out.payment)
                              refresh()
                              toast.success(out.before === out.status ? `${r.provider_name} says it is still ${out.status}` : `Refund updated: ${out.before} → ${out.status}`)
                            } catch (e) {
                              toast.error(errorMessage(e))
                            } finally {
                              setBusy(null)
                            }
                          }}
                        >
                          <RefreshCw /> Check with {r.provider_name}
                        </Button>
                      )}
                    </div>
                  </div>
                )
              })}
              {p.status === 'paid' && p.refund.blocked_reason && <p className="py-2 text-sm text-muted-foreground">{p.refund.blocked_reason}</p>}
            </Section>
          )}
          <Section title={`Webhooks from ${p.provider_name}`}>
            {p.webhooks.length ? (
              p.webhooks.map((w) => (
                <Row key={w.id} label={formatDateTime(w.received_at)}>
                  {w.event_type} <Badge variant={w.status === 'processed' ? 'success' : w.status === 'failed' ? 'destructive' : 'outline'}>{w.status}</Badge>
                </Row>
              ))
            ) : (
              <p className="py-2 text-sm text-muted-foreground">None received. Payments are also confirmed by asking {p.provider_name} directly, so this is fine.</p>
            )}
          </Section>
        </div>
      )}
      {refunding && p && (
        <RefundDialog
          p={p}
          onClose={() => setRefunding(false)}
          onDone={(d) => {
            qc.setQueryData(['admin', 'payment', p.id], d)
            refresh()
          }}
        />
      )}
    </Sheet>
  )
}

export function Transactions() {
  const [days, setDays] = useState(30)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [f, setF] = useState<PaymentFilters>({})
  const [open, setOpen] = useState<string | null>(null)
  const term = useDebounced(search)
  const filters: PaymentFilters = { ...f, search: term.trim() || undefined }
  const q = useQuery({
    queryKey: ['admin', 'payments', 'list', page, filters],
    queryFn: () => adminApi.payments({ page, page_size: PAGE_SIZE, ...filters }),
    placeholderData: keepPreviousData,
  })
  const set = (k: keyof PaymentFilters, v: string) => {
    setF((x) => ({ ...x, [k]: v || undefined }))
    setPage(1)
  }
  useEffect(() => setPage(1), [term])
  return (
    <div className="space-y-6">
      <Summary days={days} setDays={setDays} />
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
          <div>
            <CardTitle>All transactions</CardTitle>
            <CardDescription>Every top-up attempt across organizations. Click a row for the full details.</CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={() => downloadFile(adminApi.paymentsCsvUrl(filters), 'lead-orbit-transactions.csv')}>
            <Download /> Export CSV
          </Button>
        </CardHeader>
        <CardContent className="space-y-4 p-0">
          <div className="flex flex-wrap gap-2 px-6">
            <div className="relative min-w-56 flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input aria-label="Search transactions" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Organization, email, invoice or payment ID" className="pl-8" />
            </div>
            <Select aria-label="Status" value={f.status ?? ''} onChange={(e) => set('status', e.target.value)} className="w-36">
              <option value="">All statuses</option>
              <option value="paid">Paid</option>
              <option value="pending">Pending</option>
              <option value="failed">Failed</option>
              <option value="expired">Expired</option>
            </Select>
            <Select aria-label="Provider" value={f.provider ?? ''} onChange={(e) => set('provider', e.target.value)} className="w-40">
              <option value="">All providers</option>
              <option value="razorpay">Razorpay</option>
              <option value="cashfree">Cashfree</option>
            </Select>
            <Select aria-label="Currency" value={f.currency ?? ''} onChange={(e) => set('currency', e.target.value)} className="w-40">
              <option value="">All currencies</option>
              <option value="INR">INR</option>
              <option value="AED">AED</option>
              <option value="USD">USD</option>
            </Select>
            <DatePicker aria-label="From date" value={f.from ?? ''} onChange={(v) => set('from', v)} className="w-40" placeholder="From date" />
            <DatePicker aria-label="To date" value={f.to ?? ''} onChange={(v) => set('to', v)} className="w-40" placeholder="To date" />
          </div>
          {q.isLoading ? (
            <LoadingRows />
          ) : q.isError ? (
            <ErrorState error={q.error} onRetry={() => q.refetch()} />
          ) : !q.data?.items.length ? (
            <EmptyState icon={CreditCard} title="No transactions" description={term || Object.values(f).some(Boolean) ? 'Nothing matches these filters.' : 'Wallet top-ups paid through Razorpay or Cashfree appear here.'} />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Date</TH>
                    <TH>Organization</TH>
                    <TH>Paid with</TH>
                    <TH>Status</TH>
                    <TH className="text-right">Credit</TH>
                    <TH className="text-right">GST</TH>
                    <TH className="text-right">Total</TH>
                    <TH>Invoice</TH>
                  </TR>
                </THead>
                <TBody>
                  {q.data.items.map((p: AdminPayment) => {
                    const st = PAYMENT_STATUS[p.status] ?? PAYMENT_STATUS.pending
                    return (
                      <TR key={p.id} className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(p.id)} data-testid="admin-payment-row">
                        <TD className="whitespace-nowrap text-sm">
                          {formatDateTime(p.paid_at ?? p.created_at)}
                        </TD>
                        <TD>
                          <div className="font-medium">{p.organization}</div>
                          <div className="text-xs text-muted-foreground">{p.paid_by.email ?? '—'}</div>
                        </TD>
                        <TD className="text-sm">
                          {p.method_label ?? '—'}
                          <div className="max-w-44 truncate text-xs text-muted-foreground">{[p.method_detail, p.provider_name].filter(Boolean).join(' · ')}</div>
                        </TD>
                        <TD>
                          <Badge variant={st.variant}>{st.label}</Badge>
                        </TD>
                        <TD className="text-right tabular-nums">{formatMoney(p.amount, p.currency)}</TD>
                        <TD className="text-right tabular-nums text-muted-foreground">{p.tax_amount ? formatMoney(p.tax_amount, p.currency) : '—'}</TD>
                        <TD className="text-right font-semibold tabular-nums">
                          {formatMoney(p.gross_amount, p.currency)}
                          {p.refunded_amount > 0 && <div className="text-xs font-normal text-warning-strong">−{formatMoney(p.refunded_amount, p.currency)} refunded</div>}
                        </TD>
                        <TD className="whitespace-nowrap text-sm">{p.invoice_number ?? <span className="text-muted-foreground">—</span>}</TD>
                      </TR>
                    )
                  })}
                </TBody>
              </Table>
              <Pagination page={page} pageSize={PAGE_SIZE} total={q.data.total} onPage={setPage} />
            </>
          )}
        </CardContent>
      </Card>
      <PaymentDetail id={open} onClose={() => setOpen(null)} />
    </div>
  )
}
