/** Lead sources: new leads, won deals and won value by utm_source / capture channel, or by utm_campaign. */
import { useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Download, Megaphone, Trophy, Users, Wallet } from 'lucide-react'
import { toast } from 'sonner'
import { http, errorMessage } from '@/api/client'
import { cqk, crmApi } from '@/api/crm'
import { EmptyState, ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/form-controls'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { StatCard } from '@/components/audience'
import { cn } from '@/lib/utils'
import type { LeadSourceGroupBy, LeadSourceRow } from '@/types/crm'
import { money, moneyCompact, num } from './format'

const PRESETS: [string, string][] = [
  ['7', '7 days'],
  ['30', '30 days'],
  ['90', '90 days'],
  ['365', '12 months'],
  ['custom', 'Custom'],
]

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

const KIND_LABEL: Record<LeadSourceRow['kind'], string> = { utm: 'UTM', channel: 'Channel', deal: 'Deal source', campaign: 'Campaign' }

/** The CSV is fetched as text so a plan refusal (JSON) reaches the upgrade prompt. */
async function downloadCsv(url: string, name: string) {
  const res = await http.get<string>(url, { timeout: 120_000 })
  const href = URL.createObjectURL(new Blob([res.data], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = href
  a.download = /filename="?([^"]+)"?/.exec(String(res.headers['content-disposition'] ?? ''))?.[1] ?? name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export function LeadSourcesReport({ appId }: { appId: string }) {
  const api = crmApi(appId)
  const [preset, setPreset] = useState('30')
  const [custom, setCustom] = useState(() => ({ start: iso(new Date(Date.now() - 29 * 864e5)), end: iso(new Date()) }))
  const [groupBy, setGroupBy] = useState<LeadSourceGroupBy>('source')
  const [exporting, setExporting] = useState(false)
  const range = useMemo(() => {
    if (preset === 'custom') return custom
    const end = new Date()
    return { start: iso(new Date(end.getTime() - (Number(preset) - 1) * 864e5)), end: iso(end) }
  }, [preset, custom])
  const params = { start: range.start, end: range.end, group_by: groupBy }
  const q = useQuery({ queryKey: cqk.report(appId, 'lead-sources', params), queryFn: () => api.leadSources(params), placeholderData: keepPreviousData })
  const d = q.data
  const cur = d?.currency ?? 'INR'
  const maxLeads = Math.max(1, ...(d?.rows.map((r) => r.leads) ?? [1]))

  const exportCsv = async () => {
    setExporting(true)
    try {
      await downloadCsv(api.leadSourcesCsvUrl(params), `lead-sources-${groupBy}.csv`)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setExporting(false)
    }
  }

  return (
    <div className="space-y-6" data-testid="lead-sources">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap rounded-lg border bg-card p-0.5" role="radiogroup" aria-label="Date range">
          {PRESETS.map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={preset === k}
              onClick={() => setPreset(k)}
              className={cn('rounded-md px-3 py-1.5 text-sm font-medium transition', preset === k ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}
            >
              {label}
            </button>
          ))}
        </div>
        {preset === 'custom' && (
          <div className="flex items-center gap-2">
            <Input type="date" aria-label="From" className="w-40" value={custom.start} max={custom.end} onChange={(e) => e.target.value && setCustom((c) => ({ ...c, start: e.target.value }))} />
            <span className="text-sm text-muted-foreground">to</span>
            <Input type="date" aria-label="To" className="w-40" value={custom.end} min={custom.start} onChange={(e) => e.target.value && setCustom((c) => ({ ...c, end: e.target.value }))} />
          </div>
        )}
        <div className="flex rounded-lg border bg-card p-0.5" role="radiogroup" aria-label="Group by">
          {(
            [
              ['source', 'By source'],
              ['campaign', 'By campaign'],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={groupBy === k}
              onClick={() => setGroupBy(k)}
              className={cn('rounded-md px-3 py-1.5 text-sm font-medium transition', groupBy === k ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}
            >
              {label}
            </button>
          ))}
        </div>
        <Button variant="outline" className="sm:ml-auto" onClick={exportCsv} disabled={exporting || !d} title="Export as CSV (Pro)">
          <Download /> {exporting ? 'Exporting…' : 'Export CSV'}
        </Button>
      </div>

      {q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 [&>*]:min-w-0">
            {!d ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-24" />)
            ) : (
              <>
                <StatCard label="New leads" value={d.totals.leads.toLocaleString()} hint={`${d.start} to ${d.end}`} icon={Users} />
                <StatCard label="Won deals" value={d.totals.won_deals.toLocaleString()} hint="Closed won in the period" icon={Trophy} tone="success" />
                <StatCard
                  label="Won value"
                  value={<span title={money(d.totals.won_value, cur)}>{moneyCompact(d.totals.won_value, cur)}</span>}
                  hint={d.other_currency_deals ? `${d.other_currency_deals} deals in another currency not included` : `In ${cur}`}
                  icon={Wallet}
                />
                <StatCard
                  label={groupBy === 'source' ? 'Sources' : 'Campaigns'}
                  value={d.rows.length}
                  hint={d.rows[0] ? `Top: ${d.rows[0].key}` : undefined}
                  icon={Megaphone}
                />
              </>
            )}
          </div>

          <Card>
            <CardHeader>
              <CardTitle>{groupBy === 'source' ? 'Leads and revenue by source' : 'Leads and revenue by campaign'}</CardTitle>
              <CardDescription>
                {groupBy === 'source'
                  ? 'The utm_source of the first form submission or chat, otherwise how the lead was captured: form, chatbot, import or added by hand.'
                  : 'utm_campaign of the first form submission or chat.'}{' '}
                Won deals are counted for the source of their contact, whenever that contact was added. Days are in {d?.timezone ?? 'your timezone'}.
              </CardDescription>
            </CardHeader>
            {!d ? (
              <LoadingRows rows={5} />
            ) : d.rows.length === 0 ? (
              <EmptyState icon={Megaphone} title="No leads or won deals in this period" description="Try a longer date range." />
            ) : (
              <div className="overflow-x-auto">
                <Table>
                  <THead>
                    <TR>
                      <TH>{groupBy === 'source' ? 'Source' : 'Campaign'}</TH>
                      <TH className="text-right">New leads</TH>
                      <TH className="hidden w-48 sm:table-cell">
                        <span className="sr-only">Share</span>
                      </TH>
                      <TH className="text-right">Won deals</TH>
                      <TH className="text-right">Won value</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {d.rows.map((r) => (
                      <TR key={`${r.kind}:${r.key}`}>
                        <TD>
                          <span className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{r.key}</span>
                            {groupBy === 'source' && <Badge variant={r.kind === 'utm' ? 'default' : 'secondary'}>{KIND_LABEL[r.kind]}</Badge>}
                          </span>
                        </TD>
                        <TD className="text-right tabular-nums">
                          {r.leads.toLocaleString()}
                          {r.share !== null && <span className="ml-1 text-xs text-muted-foreground">({r.share}%)</span>}
                        </TD>
                        <TD className="hidden sm:table-cell">
                          <div className="h-2 rounded-full bg-muted">
                            <div className="h-2 rounded-full bg-primary/70" style={{ width: `${(100 * r.leads) / maxLeads}%` }} />
                          </div>
                        </TD>
                        <TD className="text-right tabular-nums">{r.won_deals}</TD>
                        <TD className="text-right font-medium tabular-nums" title={money(r.won_value, cur)}>
                          {num(r.won_value) ? moneyCompact(r.won_value, cur) : '—'}
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
