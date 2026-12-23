/** Header plan + wallet: one compact pill (plan | spendable balance) that opens a small wallet card. */
import { Link } from 'react-router-dom'
import { ArrowUpRight, ChevronDown, CircleAlert, Gift, Plus, Sparkles, TriangleAlert, Wallet as WalletIcon } from 'lucide-react'
import type { BillingSummary } from '@/api/billing'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { whiteLabel } from '@/lib/brand'
import { formatMoney } from '@/lib/money'
import { cn, formatDate } from '@/lib/utils'

export function WalletMenu({ orgId, data }: { orgId: string; data: BillingSummary }) {
  const plan = data.plan
  const pro = plan?.key === 'pro'
  const paid = pro || plan?.key === 'custom'
  const pastDue = plan?.status === 'past_due'
  const money = (v: number) => formatMoney(v, data.currency)
  const billing = `/orgs/${orgId}/billing`

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          className={cn(
            'group flex h-8 shrink-0 items-center rounded-full border bg-background/70 pl-1 pr-2 text-xs font-medium shadow-sm transition hover:bg-muted/60',
            data.low && 'border-danger-border bg-danger-soft hover:bg-danger-soft/80',
            pastDue && !data.low && 'border-warning-border',
          )}
          aria-label={`Plan ${plan?.name ?? ''}, wallet ${money(data.available)} available${data.low ? ', low balance' : ''}`}
          data-testid="wallet-chip"
          data-low={data.low ? 'true' : undefined}
        >
          {plan && (
            <span
              className={cn(
                'mr-1.5 hidden h-6 items-center gap-1 rounded-full px-2 text-[11px] font-semibold sm:inline-flex',
                pastDue
                  ? 'bg-warning-soft text-warning-strong'
                  : pro
                    ? 'bg-gradient-to-r from-indigo-500 to-violet-500 text-white shadow-sm'
                    : 'bg-muted text-muted-foreground',
              )}
              data-testid="plan-badge"
            >
              {pastDue ? <CircleAlert className="size-3" /> : pro ? <Sparkles className="size-3" /> : <span className="size-1.5 rounded-full bg-muted-foreground/60" />}
              {plan.name}
              {pastDue && <span className="font-medium">· past due</span>}
            </span>
          )}
          <span className={cn('flex items-center gap-1.5 tabular-nums', data.low ? 'text-danger-strong' : 'text-foreground', !plan && 'pl-1.5')}>
            {data.low ? <TriangleAlert className="size-3.5" /> : <WalletIcon className="size-3.5 text-muted-foreground" />}
            {money(data.available)}
          </span>
          <ChevronDown className="ml-1 size-3.5 text-muted-foreground transition group-data-[state=open]:rotate-180" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72 p-0" data-testid="wallet-card">
        <div className="space-y-3 p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-xs font-medium text-muted-foreground">Available to spend</div>
              <div className={cn('mt-0.5 text-2xl font-semibold tabular-nums tracking-tight', data.low && 'text-danger-strong')}>{money(data.available)}</div>
              {data.forecast?.days_left != null && (
                <div className={cn('mt-0.5 text-xs', data.forecast.days_left <= 7 ? 'font-medium text-warning-strong' : 'text-muted-foreground')} data-testid="wallet-days-left">
                  {data.forecast.days_left < 1 ? 'Runs out today at your current pace' : `About ${data.forecast.days_left} day${data.forecast.days_left === 1 ? '' : 's'} left at your current pace`}
                </div>
              )}
            </div>
            <span className="flex size-9 items-center justify-center rounded-lg bg-accent text-accent-foreground">
              <WalletIcon className="size-4" />
            </span>
          </div>
          {(data.held > 0 || data.balance !== data.available) && (
            <dl className="grid grid-cols-2 gap-2 rounded-lg bg-muted/50 p-2.5 text-xs">
              <div>
                <dt className="text-muted-foreground">Balance</dt>
                <dd className="font-medium tabular-nums">{money(data.balance)}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Held for campaigns</dt>
                <dd className="font-medium tabular-nums">{money(data.held)}</dd>
              </div>
            </dl>
          )}
          {data.low && (
            <p className="flex items-start gap-1.5 rounded-md border border-danger-border bg-danger-soft px-2.5 py-2 text-xs text-danger-strong">
              <TriangleAlert className="mt-px size-3.5 shrink-0" />
              Available credit is below your alert level of {money(data.low_balance_threshold)}. Campaigns pause when the wallet runs out.
            </p>
          )}
          {data.test_mode && <p className="text-[11px] text-muted-foreground">Simulation mode: test credit, nothing is charged for real.</p>}
        </div>
        {plan && (
          <div className="flex items-center justify-between gap-3 border-t px-4 py-3 text-xs">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 font-medium">
                {pro && <Sparkles className="size-3.5 text-violet-500" />}
                {plan.name} plan
                {pastDue && <span className="rounded-full bg-warning-soft px-1.5 py-0.5 text-[10px] text-warning-strong">Past due</span>}
              </div>
              <div className="truncate text-muted-foreground">
                {plan.scheduled_plan && plan.scheduled_plan !== plan.key
                  ? `Switches to ${plan.scheduled_plan === 'pro' ? 'Pro' : plan.scheduled_plan === 'custom' ? 'Custom' : 'Starter'}${plan.current_period_end ? ` on ${formatDate(plan.current_period_end)}` : ''}`
                  : paid && plan.current_period_end
                    ? `Renews ${formatDate(plan.current_period_end)}`
                    : pro
                      ? '20% off usage (calls excluded)'
                      : 'Pay as you go'}
              </div>
            </div>
            {!pro && data.can_manage && (
              <Link to={`${billing}#plan`} className="flex shrink-0 items-center gap-0.5 font-medium text-primary hover:underline">
                Upgrade <ArrowUpRight className="size-3.5" />
              </Link>
            )}
          </div>
        )}
        <div className="flex gap-2 border-t bg-muted/30 p-3">
          {data.can_manage && (
            <Button asChild size="sm" className="flex-1">
              <Link to={`${billing}?topup=1`}>
                <Plus /> Add credit
              </Link>
            </Button>
          )}
          <Button asChild size="sm" variant="outline" className="flex-1">
            <Link to={billing}>View billing</Link>
          </Button>
        </div>
        {!whiteLabel() && (
          <Link to={`/orgs/${orgId}/referrals`} className="flex items-center gap-2 border-t px-4 py-2.5 text-xs font-medium text-primary hover:bg-muted/40" data-testid="refer-link">
            <Gift className="size-3.5" /> Refer a business, get wallet credit
          </Link>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
