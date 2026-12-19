/** A client report's figures (services/agency/reports.py), shown in the agency's report settings as a preview and on
 * the public share page (/r/:token). Only plain numbers and simple bars, so it reads well printed or on a phone. */
import { formatMoney } from '@/lib/money'
import { cn } from '@/lib/utils'
import type { ReportData } from '@/api/agency'

export function periodLabel(d: Pick<ReportData, 'frequency' | 'start' | 'end'>) {
  const s = new Date(`${d.start}T00:00:00`)
  const e = new Date(`${d.end}T00:00:00`)
  if (d.frequency === 'monthly') return s.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
  const short = (x: Date) => x.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
  return `${short(s)} – ${short(e)} ${e.getFullYear()}`
}

function Change({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return null
  const up = value >= 0
  return (
    <span className={cn('ml-1.5 text-xs font-medium', up ? 'text-success-strong' : 'text-danger-strong')}>
      {up ? '▲' : '▼'} {Math.abs(value).toFixed(0)}%
    </span>
  )
}

function Figure({ label, value, sub, change }: { label: string; value: React.ReactNode; sub?: React.ReactNode; change?: number | null }) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">
        {value}
        <Change value={change} />
      </div>
      {sub && <div className="mt-0.5 text-xs text-muted-foreground">{sub}</div>}
    </div>
  )
}

function Bars({ title, rows }: { title: string; rows: { label: string; count: number }[] }) {
  if (!rows.length) return null
  const max = Math.max(...rows.map((r) => r.count), 1)
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="mb-3 text-sm font-medium">{title}</div>
      <ul className="space-y-2">
        {rows.map((r) => (
          <li key={r.label} className="text-sm">
            <div className="mb-1 flex justify-between gap-3">
              <span className="truncate">{r.label}</span>
              <span className="tabular-nums text-muted-foreground">{r.count}</span>
            </div>
            <div className="h-1.5 rounded-full bg-muted">
              <div className="h-1.5 rounded-full bg-primary" style={{ width: `${(100 * r.count) / max}%` }} />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${v}%`)

export function ReportView({ data, className }: { data: ReportData; className?: string }) {
  const { leads, response, conversations, bookings, calls, email, deals, ad_spend } = data
  return (
    <div className={cn('space-y-4', className)}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {leads && <Figure label="New leads" value={leads.total} change={leads.change} sub={`${leads.previous} the period before`} />}
        {response && (
          <Figure
            label="Median first reply"
            value={response.median_minutes === null ? '—' : `${response.median_minutes} min`}
            sub={`${response.responded} of ${response.leads} leads answered`}
          />
        )}
        {conversations && <Figure label="Chat conversations" value={conversations.chats} sub={`${conversations.chat_leads} became leads`} />}
        {bookings && (
          <Figure label="Appointments booked" value={bookings.booked} sub={`${bookings.held} held · ${bookings.no_show} no-show · ${bookings.cancelled} cancelled`} />
        )}
        {calls && <Figure label="AI calls answered" value={`${calls.answered} / ${calls.calls}`} sub={`${calls.minutes} minutes`} />}
        {email && <Figure label="Emails delivered" value={email.delivered} sub={`Opened ${pct(email.open_rate)} · clicked ${pct(email.click_rate)}`} />}
        {deals && (
          <Figure
            label="Deals won"
            value={deals.won}
            change={deals.change}
            sub={`${formatMoney(deals.won_amount, deals.currency)}${deals.win_rate !== null ? ` · ${deals.win_rate}% win rate` : ''}`}
          />
        )}
        {ad_spend && (
          <Figure
            label="Cost per lead"
            value={ad_spend.cost_per_lead === null ? '—' : formatMoney(ad_spend.cost_per_lead, ad_spend.currency)}
            sub={`${formatMoney(ad_spend.amount, ad_spend.currency)} ad spend`}
          />
        )}
      </div>
      {leads && (leads.by_source.length > 0 || leads.by_form.length > 0) && (
        <div className="grid gap-3 md:grid-cols-2">
          <Bars title="Leads by source" rows={leads.by_source} />
          <Bars title="Leads by form" rows={leads.by_form} />
        </div>
      )}
    </div>
  )
}
