/** Super admin: referrals, with the ones that look linked to the referring business first. A weak match (same
 * network, company domain, website, card or address) waits here for a decision; a strong match (same PAN, email,
 * UPI ID or payer phone) ends the referral by itself but can still be approved if the businesses are separate. */
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Check, Gift, ShieldAlert, X } from 'lucide-react'
import { adminReferralsApi, type AdminReferral, type ReferralFilter } from '@/api/adminReferrals'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { formatMoney } from '@/lib/money'
import { cn, formatDate } from '@/lib/utils'

const FILTERS: [ReferralFilter | '', string][] = [
  ['flagged', 'Needs a look'],
  ['', 'All'],
  ['pending', 'Signed up'],
  ['qualified', 'Topped up'],
  ['rewarded', 'Credited'],
  ['void', 'Ended'],
]

const STATUS = {
  pending: ['Signed up', 'secondary'],
  qualified: ['Topped up', 'secondary'],
  review: ['Needs review', 'warning'],
  rewarded: ['Credited', 'success'],
  void: ['Ended', 'destructive'],
} as const

const RESULT: Record<string, string> = {
  rewarded: 'Approved: credit added to both wallets',
  waiting: "Approved: the referrer is at this month's limit, so the credit follows next month",
  voided: 'Approved, but it ended anyway: the top-up was refunded or an organization was closed',
  skipped: 'Approved',
}

function Row({ r, onDecide }: { r: AdminReferral; onDecide: (r: AdminReferral, d: 'approve' | 'reject') => void }) {
  const strong = r.signals.some((s) => s.strength === 'strong')
  return (
    <div className="space-y-3 p-4" data-testid="admin-referral">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 text-sm">
          <div className="font-medium">
            {r.referred.name ?? 'Deleted organization'} <span className="font-normal text-muted-foreground">referred by</span>{' '}
            {r.referrer.name ?? 'Deleted organization'}
          </div>
          <div className="text-xs text-muted-foreground">
            Signed up {formatDate(r.signed_up_at)}
            {r.payment && ` · topped up ${formatMoney(r.payment.amount, r.payment.currency)}${r.qualified_at ? ` on ${formatDate(r.qualified_at)}` : ''}`}
            {r.rewarded_at && r.rewards.referrer != null && ` · credited ${formatMoney(r.rewards.referrer, r.rewards.referrer_currency ?? 'INR')} + ${formatMoney(r.rewards.friend ?? 0, r.rewards.friend_currency ?? 'INR')}`}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant={STATUS[r.status][1]}>{STATUS[r.status][0]}</Badge>
          {r.decision && <Badge variant="outline">{r.decision === 'approved' ? 'Approved by staff' : 'Rejected by staff'}</Badge>}
        </div>
      </div>
      {r.signals.length > 0 && (
        <ul className={cn('space-y-1 rounded-lg border p-3 text-xs', strong ? 'border-danger-border bg-danger-soft/40' : 'border-warning-border bg-warning-soft/40')}>
          {r.signals.map((s, i) => (
            <li key={`${s.kind}-${i}`} className="flex flex-wrap items-center gap-2">
              <Badge variant={s.strength === 'strong' ? 'destructive' : 'warning'}>{s.strength === 'strong' ? 'Strong' : 'Weak'}</Badge>
              <span className="font-medium">{s.label}</span>
              <span className="font-mono text-muted-foreground">{s.detail}</span>
            </li>
          ))}
        </ul>
      )}
      {r.void_reason && <p className="text-xs text-muted-foreground">Reason: {r.void_reason}</p>}
      {r.note && <p className="text-xs text-muted-foreground">Staff note: {r.note}</p>}
      {r.can_decide && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => onDecide(r, 'approve')}>
            <Check /> Separate businesses: give the credit
          </Button>
          {r.status === 'review' && (
            <Button size="sm" variant="outline" onClick={() => onDecide(r, 'reject')}>
              <X /> Linked: no credit
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

export function ReferralsAdmin() {
  const qc = useQueryClient()
  const [filter, setFilter] = useState<ReferralFilter | ''>('flagged')
  const [page, setPage] = useState(1)
  const [acting, setActing] = useState<{ r: AdminReferral; decision: 'approve' | 'reject' } | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const q = useQuery({ queryKey: ['admin', 'referrals', filter, page], queryFn: () => adminReferralsApi.list(filter, page) })

  const submit = async () => {
    if (!acting) return
    setBusy(true)
    try {
      const out = await adminReferralsApi.decide(acting.r.id, acting.decision, note.trim())
      toast.success(acting.decision === 'approve' ? (RESULT[out.result ?? 'skipped'] ?? 'Approved') : 'Rejected: no credit is given')
      setActing(null)
      setNote('')
      await qc.invalidateQueries({ queryKey: ['admin', 'referrals'] })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const d = q.data
  const review = d?.counts.review ?? 0
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5" role="tablist">
        {FILTERS.map(([k, label]) => (
          <Button key={k || 'all'} size="sm" variant={filter === k ? 'default' : 'outline'} onClick={() => { setFilter(k); setPage(1) }}>
            {label}
            {k === 'flagged' && review > 0 && <span className="ml-1 rounded-full bg-warning-soft px-1.5 text-[10px] text-warning-strong">{review}</span>}
          </Button>
        ))}
      </div>
      {q.isLoading && <LoadingRows rows={4} />}
      {q.isError && <ErrorState error={q.error} onRetry={() => void q.refetch()} />}
      {d && (
        <Card>
          {d.items.length === 0 ? (
            <EmptyState
              icon={filter === 'flagged' ? ShieldAlert : Gift}
              title={filter === 'flagged' ? 'Nothing to review' : 'No referrals here'}
              description={filter === 'flagged' ? 'Referrals that look linked to the referring business show up here.' : undefined}
            />
          ) : (
            <div className="divide-y">
              {d.items.map((r) => (
                <Row key={r.id} r={r} onDecide={(r, decision) => setActing({ r, decision })} />
              ))}
            </div>
          )}
        </Card>
      )}
      {d && d.total > d.page_size && (
        <div className="flex items-center justify-end gap-2 text-xs text-muted-foreground">
          Page {d.page} of {Math.ceil(d.total / d.page_size)}
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <Button size="sm" variant="outline" disabled={page * d.page_size >= d.total} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </div>
      )}
      <Dialog open={!!acting} onOpenChange={(o) => !o && setActing(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{acting?.decision === 'approve' ? 'Give the referral credit?' : 'Reject this referral?'}</DialogTitle>
            <DialogDescription>
              {acting?.decision === 'approve'
                ? `${acting.r.referrer.name} and ${acting.r.referred.name} get their credit now, unless the top-up was refunded or an organization was closed. This can't be undone from here.`
                : 'Neither business gets referral credit. The referrer sees "Linked to the referring business".'}
            </DialogDescription>
          </DialogHeader>
          <Field label="Note for the audit log (optional)" htmlFor="ref-note">
            <Input id="ref-note" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Different owners, shared co-working space" />
          </Field>
          <DialogFooter>
            <Button variant="outline" onClick={() => setActing(null)}>Cancel</Button>
            <Button variant={acting?.decision === 'reject' ? 'destructive' : 'default'} loading={busy} onClick={() => void submit()}>
              {acting?.decision === 'approve' ? 'Give credit' : 'Reject'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
