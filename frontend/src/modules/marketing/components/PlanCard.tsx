import { Building2, Check } from 'lucide-react'
import { cn } from '@/lib/utils'
import { money, percent, type AgencyCatalogue, type Currency, type PublicPlan } from '../pricing'
import { CtaLink } from './Buttons'
import { appHref } from '@/lib/hosts'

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
      <CtaLink to={appHref('/register')} variant={pro ? 'primary' : 'outline'} className="mt-6 w-full" arrow={pro}>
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

/** The Agency plan, as a wide card under the plan grid: base price with clients included, then per extra client. */
export function AgencyPlanCard({ agency, currency, gst, more = true }: { agency: AgencyCatalogue; currency: Currency; gst: boolean; more?: boolean }) {
  return (
    <div data-testid="plan-agency" className="relative mx-auto mt-6 grid max-w-6xl gap-6 rounded-[1.75rem] border bg-card p-7 text-left text-card-foreground shadow-card sm:p-8 lg:grid-cols-[1fr_1.3fr]">
      <div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-3 py-1 text-xs font-semibold text-primary">
          <Building2 className="size-3.5" aria-hidden /> For agencies
        </span>
        <h3 className="mt-3 text-lg font-semibold">Agency</h3>
        <p className="mt-1 text-sm text-muted-foreground">Run every client's leads from one account, under your own brand.</p>
        <div className="mt-5 flex flex-wrap items-baseline gap-x-1.5">
          <span className="text-5xl font-semibold tracking-[-0.03em] tabular-nums">{money(agency.base_price, currency)}</span>
          <span className="whitespace-nowrap text-sm text-muted-foreground">/month{gst ? ' + GST' : ''}</span>
        </div>
        <p className="mt-2 text-sm font-medium text-primary">
          {agency.included_clients} clients included, then {money(agency.extra_client_price, currency)} per client per month
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <CtaLink to={appHref('/register?agency=1')} variant="primary" arrow>
            Start as an agency
          </CtaLink>
          {more && (
            <CtaLink to="/agencies" variant="outline">
              How it works
            </CtaLink>
          )}
        </div>
      </div>
      <Features
        items={[
          ...agency.features,
          'White label: your logo, colours, emails and your own app address',
          'Scheduled client reports with a share link',
          'Hand a client their workspace whenever they leave',
        ]}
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
