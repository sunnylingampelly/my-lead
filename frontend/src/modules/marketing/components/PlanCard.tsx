import { Check } from 'lucide-react'
import { cn } from '@/lib/utils'
import { money, percent, type Currency, type PublicPlan } from '../pricing'
import { CtaLink } from './Buttons'

/** A plan card with live price. Pro gets the animated gradient ring and the "Best value" badge. */
export function PlanCard({ plan, currency, gst, compact }: { plan: PublicPlan; currency: Currency; gst: boolean; compact?: boolean }) {
  const pro = plan.key === 'pro'
  return (
    <div
      data-testid={`plan-${plan.key}`}
      className={cn('relative flex flex-col rounded-[1.75rem] border bg-card p-7 text-card-foreground shadow-card sm:p-8', pro && 'mk-ring border-transparent')}
    >
      {pro && (
        <span className="absolute -top-3 left-7 rounded-full bg-gradient-to-r from-indigo-500 to-violet-500 px-3 py-1 text-xs font-semibold text-white shadow-lg shadow-indigo-500/30">
          Best value
        </span>
      )}
      <h3 className="text-lg font-semibold">{plan.name}</h3>
      <p className={cn('mt-1 text-sm text-muted-foreground', !compact && 'min-h-10')}>{plan.tagline}</p>
      <div className="mt-6 flex flex-wrap items-baseline gap-x-1.5">
        <span className="text-5xl font-semibold tracking-[-0.03em] tabular-nums">{money(plan.price, currency)}</span>
        <span className="whitespace-nowrap text-sm text-muted-foreground">
          /month{plan.price > 0 && gst ? ' + GST' : ''}
        </span>
      </div>
      <p className={cn('mt-2 text-sm font-medium', plan.usage_discount > 0 ? 'text-primary' : 'text-muted-foreground')}>
        {plan.usage_discount > 0 ? `${percent(plan.usage_discount)} off usage (calls excluded)` : 'Usage at standard rates'}
      </p>
      <CtaLink to="/register" variant={pro ? 'primary' : 'outline'} className="mt-6 w-full" arrow={pro}>
        {pro ? 'Start free, upgrade anytime' : 'Start free'}
      </CtaLink>
      {!compact && <Features items={plan.features} />}
    </div>
  )
}

/** The Custom plan: Starter plus the extras you pick, priced per item. Links to the builder on /pricing. */
export function CustomPlanCard({ from, currency, gst, href = '#custom' }: { from: number | undefined; currency: Currency; gst: boolean; href?: string }) {
  return (
    <div data-testid="plan-custom" className="relative flex flex-col rounded-[1.75rem] border border-dashed border-primary/40 bg-card p-7 text-card-foreground shadow-card sm:p-8">
      <span className="absolute -top-3 left-7 rounded-full border border-primary/30 bg-card px-3 py-1 text-xs font-semibold text-primary">New</span>
      <h3 className="text-lg font-semibold">Custom</h3>
      <p className="mt-1 min-h-10 text-sm text-muted-foreground">Starter plus exactly the extras you need.</p>
      <div className="mt-6 flex flex-wrap items-baseline gap-x-1.5">
        <span className="text-sm text-muted-foreground">from</span>
        <span className="text-5xl font-semibold tracking-[-0.03em] tabular-nums">{from !== undefined ? money(from, currency) : '…'}</span>
        <span className="whitespace-nowrap text-sm text-muted-foreground">/item/month{gst ? ' + GST' : ''}</span>
      </div>
      <p className="mt-2 text-sm font-medium text-muted-foreground">Usage at standard rates</p>
      <CtaLink to={href} variant="outline" className="mt-6 w-full" arrow>
        Build your plan
      </CtaLink>
      <Features
        items={['Everything in Starter', 'Add team members, contacts, workflows, chatbots and more', 'Pick only the Pro features you use', 'Bigger changes apply now; smaller ones at renewal']}
      />
    </div>
  )
}

/** The feature list under a plan's button, after a divider. */
function Features({ items }: { items: string[] }) {
  return (
    <div className="mt-7 border-t pt-6">
      <p className="mb-4 text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">What's included</p>
      <ul className="space-y-3 text-sm">
        {items.map((f) => (
          <li key={f} className="flex gap-2.5">
            <Check className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
            <span>{f}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function PlanCardSkeleton() {
  return <div className="h-[420px] animate-pulse rounded-[1.75rem] border bg-muted/60" aria-hidden />
}
