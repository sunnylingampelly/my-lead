/** Voice overview and campaigns. Every voice campaign is an AI-agent call; agents have their own pages and Lead Orbit picks caller numbers automatically. */
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Bot, CalendarClock, CircleDollarSign, Clock, MoreHorizontal, PhoneCall, PhoneIncoming, Search, UserMinus } from 'lucide-react'
import { useVoiceCampaigns, useVoiceOverview, voiceApi, vqk } from '@/api/voice'
import { errorMessage } from '@/api/client'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/form-controls'
import { Skeleton } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Pagination, StatCard } from '@/components/audience'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatCount } from '@/lib/regions'
import { cn, formatDate, formatDateTime, timeAgo } from '@/lib/utils'
import { UaeVoiceComingSoon } from './UaeComingSoon'
import type { VoiceCampaignListItem } from '@/types/voice'
import { CampaignStatusBadge, pct } from '../email/components'
import { formatMoney } from '@/lib/money'
import { CATEGORY_LABEL, formatDuration } from './format'
import { NewVoiceCampaignButton } from './VoiceCampaignEditorPage'
import { SetupChecklist } from '../email/campaignKit'

function useCrumbs(label: string) {
  const { app, org } = useWorkspace()
  return [{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${app!.id}` }, { label: 'Voice', to: `/apps/${app!.id}/voice` }, { label }]
}

const answerRate = (s: VoiceCampaignListItem['stats']) => {
  if (!s) return null
  const fin = s.answered + s.voicemail + s.no_answer + s.busy + s.failed
  return fin ? (100 * s.answered) / fin : null
}

// ------------------------------------------------------------------ overview

export function VoiceOverviewPage() {
  const { app, can } = useWorkspace()
  const q = useVoiceOverview(app!.id)
  const f = (n: number) => formatCount(n, app!.default_country)
  const base = `/apps/${app!.id}/voice`
  const spend = q.data ? Object.entries(q.data.last_30_days.spend) : []
  return (
    <>
      <PageHeader
        breadcrumbs={useCrumbs('Overview')}
        title="Voice"
        description="AI calls over the last 30 days, from provider call records."
        actions={can('campaigns.write') && !q.data?.setup.coming_soon && <NewVoiceCampaignButton />}
      />
      {q.data?.setup.coming_soon && <UaeVoiceComingSoon appId={app!.id} reason={q.data.setup.coming_soon} rules={q.data.setup.market_rules ?? []} />}
      {q.data && !q.data.setup.coming_soon && (
        <SetupChecklist
          testId="voice-setup"
          title="Finish voice setup before your first campaign"
          items={[
            ...(q.data.setup.dlt_required
              ? [{ key: 'dlt', label: 'DLT registration', done: q.data.setup.dlt_registered, to: `${base}/registration`, term: 'pe_id' }]
              : []),
            {
              key: 'agent',
              label: 'Create and activate an AI calling agent',
              done: !!q.data.agents?.active,
              to: `${base}/agents`,
            },
            {
              key: 'consent',
              label: q.data.setup.default_country === 'US' ? 'Contacts with call consent (TCPA)' : 'Contacts with call consent',
              done: q.data.setup.consented > 0,
              to: `/apps/${app!.id}/audience/import`,
              term: q.data.setup.default_country === 'US' ? 'tcpa' : 'consent',
            },
          ]}
        />
      )}
      {q.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        q.data && (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
              <StatCard label="People called" value={f(q.data.last_30_days.attempted)} icon={PhoneCall} hint={`${f(q.data.last_30_days.campaigns)} campaigns · ${f(q.data.last_30_days.attempts)} attempts`} />
              <StatCard label="Answer rate" value={pct(q.data.last_30_days.answer_rate)} icon={PhoneIncoming} tone="success" hint={`${f(q.data.last_30_days.answered)} answered`} />
              <StatCard label="Talk time" value={formatDuration(q.data.last_30_days.talk_seconds)} icon={Clock} hint={`${f(q.data.last_30_days.billable_minutes)} billable minutes`} />
              <StatCard label="Spend" value={spend.length ? spend.map(([cur, v]) => formatMoney(v, cur)).join(' + ') : '—'} icon={CircleDollarSign} hint="Minutes × per-minute price" />
              <StatCard label="Opt-outs" value={f(q.data.last_30_days.opted_out)} icon={UserMinus} hint="Pressed 9 during a call" />
            </div>
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
              <Card className="lg:col-span-2">
                <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                  <CardTitle>Recent campaigns</CardTitle>
                  <Button variant="link" size="sm" asChild>
                    <Link to={`${base}/campaigns`}>All campaigns</Link>
                  </Button>
                </CardHeader>
                {q.data.recent.length === 0 ? (
                  <EmptyState icon={PhoneCall} title="No voice campaigns yet" description="Pick an AI agent and an audience. The agent holds each conversation, and the platform handles calling hours, retries and opt-outs." action={can('campaigns.write') && <NewVoiceCampaignButton variant="outline" />} />
                ) : (
                  <ul className="divide-y border-t">
                    {q.data.recent.map((c) => (
                      <li key={c.id}>
                        <Link to={c.status === 'draft' ? `${base}/campaigns/${c.id}/edit` : `${base}/campaigns/${c.id}`} className="flex items-center gap-4 px-5 py-3 transition hover:bg-muted/40">
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-sm font-medium">{c.name}</div>
                            <div className="text-xs text-muted-foreground">{CATEGORY_LABEL[c.category]}</div>
                          </div>
                          {c.stats && c.stats.attempted > 0 && (
                            <div className="hidden text-right text-xs sm:block">
                              <div className="tabular-nums">{pct(answerRate(c.stats))} answered</div>
                              <div className="tabular-nums text-muted-foreground">{f(c.stats.attempted)} called</div>
                            </div>
                          )}
                          <CampaignStatusBadge status={c.status} />
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <div className="space-y-6">
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <CalendarClock className="size-4" /> Upcoming
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    {q.data.upcoming.length === 0 ? (
                      <p className="text-sm text-muted-foreground">Nothing scheduled.</p>
                    ) : (
                      <ul className="space-y-3">
                        {q.data.upcoming.map((c) => (
                          <li key={c.id}>
                            <Link className="text-sm font-medium hover:text-primary" to={`${base}/campaigns/${c.id}`}>
                              {c.name}
                            </Link>
                            <div className="text-xs text-muted-foreground">{c.scheduled_at && formatDateTime(c.scheduled_at)}</div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle>Calling rules</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2 text-sm text-muted-foreground">
                    <p>🇮🇳 Promotional calls 09:00–21:00 from 140-series numbers; service calls from 160-series.</p>
                    <p>🇺🇸 Marketing calls 08:00–21:00 local time, only to people with prior written consent (TCPA).</p>
                    <p>Pressing 9 during any call opts the person out straight away.</p>
                    <div className="grid gap-2 pt-2">
                      <Button variant="outline" className="justify-start" asChild>
                        <Link to={`${base}/agents`}>
                          <Bot /> AI agents ({q.data.agents?.active ?? 0} active)
                        </Link>
                      </Button>
                    </div>
                  </CardContent>
                </Card>
              </div>
            </div>
          </div>
        )
      )}
    </>
  )
}

// ------------------------------------------------------------------ campaigns

const TABS = [
  ['', 'All'],
  ['draft', 'Drafts'],
  ['scheduled', 'Scheduled'],
  ['sending', 'Calling'],
  ['completed', 'Finished'],
] as const

export function VoiceCampaignsPage() {
  const { app, can } = useWorkspace()
  const appId = app!.id
  // UAE apps while UAE calling is off: "coming soon" instead of a "New campaign" action.
  const uaeSoon = useVoiceOverview(appId).data?.setup.coming_soon
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [page, setPage] = useState(1)
  const [del, setDel] = useState<VoiceCampaignListItem | null>(null)
  useEffect(() => {
    const t = setTimeout(() => {
      setDebounced(search)
      setPage(1)
    }, 300)
    return () => clearTimeout(t)
  }, [search])
  const q = useVoiceCampaigns(appId, { page, page_size: 20, status: status || undefined, search: debounced || undefined })
  const f = (n: number) => formatCount(n, app!.default_country)
  const base = `/apps/${appId}/voice/campaigns`
  const open = (c: VoiceCampaignListItem) => navigate(c.status === 'draft' ? `${base}/${c.id}/edit` : `${base}/${c.id}`)
  return (
    <>
      <PageHeader breadcrumbs={useCrumbs('Campaigns')} title="Voice campaigns" description="Drafts, scheduled calling and results." actions={can('campaigns.write') && !uaeSoon && <NewVoiceCampaignButton />} />
      {uaeSoon && (
        <p className="mb-4 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong" data-testid="voice-uae-banner">
          <strong>Coming soon for the UAE.</strong> {uaeSoon}
        </p>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b p-3">
          <div className="flex gap-1">
            {TABS.map(([k, label]) => (
              <button key={k} onClick={() => { setStatus(k); setPage(1) }} className={cn('rounded-full px-3 py-1.5 text-xs font-medium transition', status === k ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}>
                {label}
              </button>
            ))}
          </div>
          <div className="relative ml-auto w-full sm:w-64">
            <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
            <Input className="pl-8" placeholder="Search campaigns" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search campaigns" data-page-search />
          </div>
        </div>
        {q.isLoading ? (
          <LoadingRows />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data?.items.length ? (
          <EmptyState icon={PhoneCall} title={debounced || status ? 'No campaigns match' : 'No voice campaigns yet'} description="Campaigns you create appear here with their results." action={can('campaigns.write') && !debounced && !status && <NewVoiceCampaignButton variant="outline" />} />
        ) : (
          <>
            <Table>
              <THead>
                <TR>
                  <TH>Campaign</TH>
                  <TH>Status</TH>
                  <TH className="text-right">Recipients</TH>
                  <TH className="text-right">Answered</TH>
                  <TH className="text-right">Cost</TH>
                  <TH>Date</TH>
                  <TH className="w-10" />
                </TR>
              </THead>
              <TBody>
                {q.data.items.map((c) => (
                  <TR key={c.id} className="cursor-pointer" onClick={() => open(c)}>
                    <TD>
                      <div className="font-medium">{c.name}</div>
                      <div className="text-xs text-muted-foreground">{CATEGORY_LABEL[c.category]}</div>
                    </TD>
                    <TD>
                      <CampaignStatusBadge status={c.status} />
                    </TD>
                    <TD className="text-right tabular-nums">{c.recipient_count ? f(c.recipient_count) : '—'}</TD>
                    <TD className="text-right tabular-nums">{pct(answerRate(c.stats))}</TD>
                    <TD className="text-right tabular-nums">{c.stats && c.stats.attempts ? formatMoney(c.stats.cost, c.currency) : '—'}</TD>
                    <TD className="whitespace-nowrap text-xs text-muted-foreground">
                      {c.launched_at ? formatDate(c.launched_at) : c.scheduled_at ? `Scheduled ${formatDateTime(c.scheduled_at)}` : `Edited ${timeAgo(c.updated_at)}`}
                    </TD>
                    <TD onClick={(e) => e.stopPropagation()}>
                      {can('campaigns.write') && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label={`Actions for ${c.name}`}>
                              <MoreHorizontal />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem onSelect={() => open(c)}>{c.status === 'draft' ? 'Edit' : 'View report'}</DropdownMenuItem>
                            <DropdownMenuItem
                              onSelect={async () => {
                                try {
                                  const d = await voiceApi(appId).duplicateCampaign(c.id)
                                  navigate(`${base}/${d.id}/edit`)
                                } catch (e) {
                                  toast.error(errorMessage(e))
                                }
                              }}
                            >
                              Duplicate
                            </DropdownMenuItem>
                            {c.status === 'draft' && (
                              <>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem className="text-destructive" onSelect={() => setDel(c)}>
                                  Delete
                                </DropdownMenuItem>
                              </>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />
          </>
        )}
      </Card>
      <ConfirmDialog
        open={!!del}
        onOpenChange={(o) => !o && setDel(null)}
        title={`Delete “${del?.name}”?`}
        description="The draft is removed permanently."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          try {
            await voiceApi(appId).deleteCampaign(del!.id)
            await qc.invalidateQueries({ queryKey: vqk.all(appId) })
            toast.success('Draft deleted')
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setDel(null)
          }
        }}
      />
    </>
  )
}
