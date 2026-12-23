/** Refer & earn: the organization's referral link, how the reward works, and the businesses it has brought. */
import { Navigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, Gift, Mail, MessageCircle, Send, Wallet } from 'lucide-react'
import { referralsApi, type ReferralRow, type ReferralStatus } from '@/api/referrals'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/misc'
import { whiteLabel } from '@/lib/brand'
import { formatMoney } from '@/lib/money'
import { formatDate } from '@/lib/utils'

const STATUS: Record<ReferralStatus, { label: string; variant: 'secondary' | 'warning' | 'success' | 'destructive' }> = {
  pending: { label: 'Signed up', variant: 'secondary' },
  qualified: { label: 'Topped up', variant: 'warning' },
  review: { label: 'Being checked', variant: 'warning' },
  rewarded: { label: 'Credited', variant: 'success' },
  void: { label: 'Not eligible', variant: 'destructive' },
}

function rowNote(r: ReferralRow): string {
  if (r.status === 'pending') return 'Waiting for their first top-up'
  if (r.status === 'qualified') return r.reward_at ? `Credit on ${formatDate(r.reward_at)}` : 'Credit soon'
  if (r.status === 'review') return 'We are checking this referral; credit follows once it is confirmed'
  if (r.status === 'rewarded') return `${formatMoney(r.reward ?? 0, r.currency ?? 'INR')} added ${r.rewarded_at ? formatDate(r.rewarded_at) : ''}`
  return r.void_reason ?? ''
}

export function ReferralsPage() {
  const { orgId } = useParams()
  const q = useQuery({ queryKey: ['referrals', orgId], queryFn: () => referralsApi.overview(orgId!), enabled: !!orgId })

  if (whiteLabel()) return <Navigate to={`/orgs/${orgId}/billing`} replace />

  const d = q.data
  const t = d?.terms
  const money = (v: number) => formatMoney(v, t?.currency ?? 'INR')
  const copy = (text: string, what: string) => navigator.clipboard?.writeText(text).then(() => toast.success(`${what} copied`))
  const pitch = d?.link && t
    ? `I use Lead Orbit for leads, CRM and follow-ups. Sign up with my link and get ${money(t.friend_reward)} wallet credit after your first top-up: ${d.link}`
    : ''

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        title="Refer & earn"
        description="Invite other businesses to Lead Orbit. When they top up, you both get wallet credit."
        breadcrumbs={[{ label: 'Billing', to: `/orgs/${orgId}/billing` }, { label: 'Refer & earn' }]}
      />
      {q.isLoading && <LoadingRows rows={5} />}
      {q.isError && <ErrorState error={q.error} onRetry={() => q.refetch()} />}

      {d?.invited_by && (
        <Card className="mb-6 border-success-border bg-success-soft/40" data-testid="invited-by">
          <CardContent className="flex items-start gap-3 p-4 text-sm">
            <Gift className="mt-0.5 size-5 shrink-0 text-success-strong" />
            <div>
              <div className="font-medium">You joined through {d.invited_by.referrer ?? 'a referral'}</div>
              <div className="text-muted-foreground">
                {d.invited_by.status === 'pending' && t && `Top up ${money(t.min_topup)} or more within ${t.qualify_days} days of signing up to get ${money(t.friend_reward)} credit.`}
                {d.invited_by.status === 'qualified' && `Your welcome credit arrives${d.invited_by.reward_at ? ` on ${formatDate(d.invited_by.reward_at)}` : ' soon'}.`}
                {d.invited_by.status === 'review' && 'We are checking your referral. Your welcome credit follows once it is confirmed.'}
                {d.invited_by.status === 'rewarded' && `${formatMoney(d.invited_by.reward ?? 0, d.invited_by.currency ?? 'INR')} was added to your wallet.`}
                {d.invited_by.status === 'void' && 'This referral is no longer eligible for credit.'}
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {d && !d.enabled && (
        <EmptyState icon={Gift} title="Referrals are paused" description="Lead Orbit isn't taking new referrals right now. Check back later." />
      )}

      {d?.enabled && d.link && t && (
        <>
          <Card className="mb-6">
            <CardHeader>
              <CardTitle>Your referral link</CardTitle>
              <CardDescription>
                You get {money(t.reward)} and they get {money(t.friend_reward)}, as wallet credit, once they top up {money(t.min_topup)} or more.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-col gap-2 sm:flex-row">
                <code className="flex-1 truncate rounded-md border bg-muted/50 px-3 py-2 text-sm" data-testid="referral-link">{d.link}</code>
                <Button onClick={() => copy(d.link!, 'Link')}>
                  <Copy /> Copy link
                </Button>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button asChild variant="outline" size="sm">
                  <a href={`https://wa.me/?text=${encodeURIComponent(pitch)}`} target="_blank" rel="noreferrer">
                    <MessageCircle /> Share on WhatsApp
                  </a>
                </Button>
                <Button asChild variant="outline" size="sm">
                  <a href={`mailto:?subject=${encodeURIComponent('Try Lead Orbit')}&body=${encodeURIComponent(pitch)}`}>
                    <Mail /> Email
                  </a>
                </Button>
                <Button variant="outline" size="sm" onClick={() => copy(pitch, 'Message')}>
                  <Send /> Copy message
                </Button>
                <span className="self-center text-xs text-muted-foreground">Code: <span className="font-mono">{d.code}</span></span>
              </div>
            </CardContent>
          </Card>

          <div className="mb-6 grid gap-3 sm:grid-cols-3">
            {[
              ['1', 'Share your link', 'With a business that could use Lead Orbit.'],
              ['2', 'They sign up and top up', `A first top-up of ${money(t.min_topup)} or more within ${t.qualify_days} days.`],
              ['3', 'You both get credit', `${t.hold_days} days later: ${money(t.reward)} for you, ${money(t.friend_reward)} for them.`],
            ].map(([n, title, body]) => (
              <div key={n} className="rounded-xl border p-4">
                <span className="flex size-7 items-center justify-center rounded-full bg-accent text-sm font-semibold text-accent-foreground">{n}</span>
                <div className="mt-2 text-sm font-medium">{title}</div>
                <p className="mt-0.5 text-xs text-muted-foreground">{body}</p>
              </div>
            ))}
          </div>

          {d.stats && (
            <dl className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="referral-stats">
              {[
                ['Signed up', String(d.stats.signed_up)],
                ['Waiting for credit', String(d.stats.qualified)],
                ['Credited', String(d.stats.rewarded)],
                ['You earned', money(d.stats.earned)],
              ].map(([k, v]) => (
                <div key={k} className="rounded-xl border p-4">
                  <dt className="text-xs text-muted-foreground">{k}</dt>
                  <dd className="mt-1 text-xl font-semibold tabular-nums">{v}</dd>
                </div>
              ))}
            </dl>
          )}

          <Card className="mb-6">
            <CardHeader>
              <CardTitle>Businesses you referred</CardTitle>
            </CardHeader>
            <CardContent>
              {!d.referrals?.length ? (
                <p className="text-sm text-muted-foreground">No one yet. Share your link to get started.</p>
              ) : (
                <ul className="divide-y">
                  {d.referrals.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                      <div className="min-w-0">
                        <div className="font-medium">{r.business}</div>
                        <div className="text-xs text-muted-foreground">Signed up {formatDate(r.signed_up_at)} · {rowNote(r)}</div>
                      </div>
                      <Badge variant={STATUS[r.status].variant}>{STATUS[r.status].label}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <p className="flex items-start gap-2 text-xs text-muted-foreground">
            <Wallet className="mt-px size-3.5 shrink-0" />
            Credit is added to the wallet for Lead Orbit services. It isn't cash and can't be refunded or withdrawn. Credit isn't
            given for your own or linked businesses (for example the same owner, tax ID or payment method), or if the top-up is
            refunded; some referrals are checked by our team before the credit is added. Up to {t.max_per_month} rewards a month; more
            are credited the next month.
          </p>
        </>
      )}
    </div>
  )
}
