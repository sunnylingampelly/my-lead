/** Prospects: find companies that fit your ideal customer, see what their websites say, who decides, and a
 * verified email, then add the best ones to the CRM. */
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  BadgeCheck,
  Building2,
  ExternalLink,
  Globe,
  Mail,
  MapPin,
  Pause,
  Play,
  Plus,
  Radar,
  RefreshCw,
  Search,
  ShieldBan,
  Star,
  Trash2,
  UserRound,
  X,
} from 'lucide-react'
import { errorMessage } from '@/api/client'
import {
  type CompanyFilters,
  type EmailStatus,
  pqk,
  type ProspectCountry,
  type ProspectSearch,
  prospectsApi,
  searchPending,
  type ProspectsMeta,
  type SearchInput,
  useExclusions,
  useProspectCompanies,
  useProspectCompany,
  useProspectSearches,
  useProspectsMeta,
} from '@/api/prospects'
import { Checkbox, Pagination, StatCard } from '@/components/audience'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Sheet } from '@/components/ui/sheet'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, timeAgo } from '@/lib/utils'
import { formatMoney } from '@/lib/money'

const COUNTRY: Record<ProspectCountry, string> = { IN: 'India', AE: 'UAE', US: 'United States' }

const EMAIL_BADGE: Record<EmailStatus, { label: string; variant: 'success' | 'warning' | 'secondary' | 'destructive' }> = {
  verified: { label: 'Verified', variant: 'success' },
  risky: { label: 'Risky', variant: 'warning' },
  guess: { label: 'Not verified', variant: 'secondary' },
  unknown: { label: 'Unknown', variant: 'warning' },
  invalid: { label: 'Invalid', variant: 'destructive' },
  none: { label: 'No email', variant: 'secondary' },
}

const SENIORITY: Record<string, string> = { owner: 'Owner / founder', exec: 'Leadership', manager: 'Manager', other: 'Team', inbox: 'General inbox' }

export function EmailBadge({ status }: { status: EmailStatus }) {
  const b = EMAIL_BADGE[status] ?? EMAIL_BADGE.none
  return <Badge variant={b.variant} data-testid="email-status">{b.label}</Badge>
}

function FitScore({ score }: { score: number }) {
  const tone = score >= 70 ? 'bg-emerald-500' : score >= 45 ? 'bg-amber-500' : 'bg-slate-400'
  return (
    <div className="flex items-center gap-2" title={`Fit score ${score} of 100`} data-testid="fit-score">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <div className={cn('h-full rounded-full', tone)} style={{ width: `${Math.max(4, score)}%` }} />
      </div>
      <span className="w-6 text-xs font-semibold tabular-nums">{score}</span>
    </div>
  )
}

// ------------------------------------------------------------------ page

export function ProspectsPage() {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const write = can('crm.write')
  const qc = useQueryClient()
  const searches = useProspectSearches(appId)
  // After starting a search, keep checking for a while: the run starts in the background after the request.
  const [watchUntil, setWatchUntil] = useState(0)
  const [, setTick] = useState(0)
  useEffect(() => {
    if (!watchUntil) return
    const t = setInterval(() => (Date.now() > watchUntil ? setWatchUntil(0) : setTick((n) => n + 1)), 2000)
    return () => clearInterval(t)
  }, [watchUntil])
  const watch = () => setWatchUntil(Date.now() + 20_000)
  const running = !!searches.data?.some(searchPending)
  const meta = useProspectsMeta(appId, running || watchUntil > 0)
  // "Researching…" only while work really is in progress (not during the watch window).
  const busy = running || (meta.data?.counts.queued ?? 0) > 0
  // New companies, research or verifications: reload the list (it may have loaded before the run started).
  const progress = meta.data ? `${meta.data.counts.companies}/${meta.data.counts.researched}/${meta.data.counts.verified_emails}/${meta.data.counts.promoted}` : ''
  useEffect(() => {
    if (progress) void qc.invalidateQueries({ queryKey: [...pqk.all(appId), 'companies'] })
  }, [progress, appId, qc])
  const [tab, setTab] = useState('companies')
  const [creating, setCreating] = useState(false)
  const c = meta.data?.counts

  return (
    <>
      <PageHeader
        title="Prospects"
        description="Find companies that fit your ideal customer, learn about them from their websites, and reach the person who decides."
        actions={
          write && (
            <Button onClick={() => setCreating(true)} data-testid="new-search">
              <Plus /> New search
            </Button>
          )
        }
      />
      {meta.data && !meta.data.live && (
        <div className="mb-5 rounded-lg border border-warning-border bg-warning-soft px-4 py-2.5 text-sm text-warning-strong" data-testid="prospects-simulated">
          <strong>Simulation mode.</strong> Searches return sample companies on <code>.example</code> websites and nothing is charged. Live searches use Google
          Maps listings (DataForSEO) or OpenStreetMap once the platform turns them on.
        </div>
      )}
      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5" data-testid="prospect-kpis">
        <StatCard label="Companies" value={c?.companies ?? '—'} icon={Building2} hint={busy ? 'Researching…' : `${c?.researched ?? 0} researched`} />
        <StatCard label="Decision makers" value={c?.decision_makers ?? '—'} icon={UserRound} hint="Named on their sites" />
        <StatCard label="Verified emails" value={c?.verified_emails ?? '—'} icon={BadgeCheck} hint="Safe to contact" tone="success" />
        <StatCard label="Added to CRM" value={c?.promoted ?? '—'} icon={Star} hint="Companies" />
        <StatCard label="Searches" value={searches.data?.length ?? '—'} icon={Radar} hint={running ? 'Running now' : 'Saved profiles'} />
      </div>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="companies">Companies</TabsTrigger>
          <TabsTrigger value="searches">Searches</TabsTrigger>
          <TabsTrigger value="exclusions">Do not contact</TabsTrigger>
        </TabsList>
        <TabsContent value="companies" className="mt-4">
          <CompaniesTab appId={appId} searches={searches.data ?? []} busy={busy} write={write} onNew={() => setCreating(true)} />
        </TabsContent>
        <TabsContent value="searches" className="mt-4">
          <SearchesTab appId={appId} write={write} onNew={() => setCreating(true)} onRun={watch} />
        </TabsContent>
        <TabsContent value="exclusions" className="mt-4">
          <ExclusionsTab appId={appId} write={write} />
        </TabsContent>
      </Tabs>
      {creating && meta.data && (
        <NewSearchDialog
          appId={appId}
          meta={meta.data}
          onClose={(created) => {
            setCreating(false)
            if (created) {
              setTab('companies')
              watch()
            }
          }}
        />
      )}
    </>
  )
}

// ------------------------------------------------------------------ companies

function CompaniesTab({ appId, searches, busy, write, onNew }: { appId: string; searches: ProspectSearch[]; busy: boolean; write: boolean; onNew: () => void }) {
  const [f, setF] = useState<CompanyFilters>({ page: 1, page_size: 25 })
  const [open, setOpen] = useState<string | null>(null)
  const q = useProspectCompanies(appId, f, busy)
  const set = (patch: Partial<CompanyFilters>) => setF((x) => ({ ...x, page: 1, ...patch }))

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" />
          <Input className="pl-8" placeholder="Search name, website or city" aria-label="Search companies" value={f.q ?? ''} onChange={(e) => set({ q: e.target.value || undefined })} />
        </div>
        <Select aria-label="Search" className="w-auto" value={f.search_id ?? ''} onChange={(e) => set({ search_id: e.target.value || undefined })}>
          <option value="">All searches</option>
          {searches.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Email" className="w-auto" value={f.email ?? ''} onChange={(e) => set({ email: e.target.value || undefined })}>
          <option value="">Any email</option>
          <option value="verified">Verified email</option>
          <option value="risky">Risky email</option>
          <option value="guess">Not verified yet</option>
        </Select>
        <Select aria-label="Minimum fit" className="w-auto" value={String(f.min_score ?? '')} onChange={(e) => set({ min_score: e.target.value ? Number(e.target.value) : undefined })}>
          <option value="">Any fit</option>
          <option value="70">Fit 70+</option>
          <option value="50">Fit 50+</option>
        </Select>
        <Select aria-label="Signal" className="w-auto" value={f.signal ?? ''} onChange={(e) => set({ signal: e.target.value || undefined })}>
          <option value="">Any signal</option>
          <option value="hiring">Hiring now</option>
          <option value="ads">Runs ads</option>
          <option value="booking">Online booking</option>
        </Select>
        <Select aria-label="Status" className="w-auto" value={f.status ?? ''} onChange={(e) => set({ status: e.target.value || undefined })}>
          <option value="">Not excluded</option>
          <option value="new">New</option>
          <option value="promoted">In CRM</option>
          <option value="excluded">Excluded</option>
        </Select>
        {busy && (
          <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground" data-testid="researching">
            <RefreshCw className="size-3.5 animate-spin" /> Finding and researching companies…
          </span>
        )}
      </div>
      {q.isLoading ? (
        <LoadingRows rows={6} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.items.length ? (
        <EmptyState
          icon={Radar}
          title={searches.length ? 'No companies match' : 'Find your first prospects'}
          description={searches.length ? 'Try other filters, or run a search again.' : 'Describe your ideal customer (what they do and where) and Signalcraft finds matching companies, who runs them and how to reach them.'}
          action={write && !searches.length ? <Button onClick={onNew}><Plus /> New search</Button> : undefined}
        />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <THead>
              <TR>
                <TH>Company</TH>
                <TH>Fit</TH>
                <TH className="hidden lg:table-cell">Signals</TH>
                <TH>Decision maker</TH>
                <TH>Email</TH>
              </TR>
            </THead>
            <TBody>
              {q.data.items.map((c) => (
                <TR key={c.id} className="cursor-pointer" onClick={() => setOpen(c.id)} data-testid="prospect-row">
                  <TD>
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      {c.status === 'promoted' && <Badge variant="success">In CRM</Badge>}
                      {c.status === 'excluded' && <Badge variant="destructive">Excluded</Badge>}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {c.domain}
                      {c.city ? ` · ${c.city}` : ''}
                    </div>
                  </TD>
                  <TD>{c.research_status === 'queued' ? <span className="text-xs text-muted-foreground">Researching…</span> : <FitScore score={c.fit_score} />}</TD>
                  <TD className="hidden lg:table-cell">
                    <div className="flex max-w-xs flex-wrap gap-1">
                      {(c.signal_labels ?? []).slice(0, 3).map((s) => (
                        <Badge key={s} variant="outline" className="text-[11px]">
                          {s}
                        </Badge>
                      ))}
                      {c.research_status === 'unreachable' && <span className="text-xs text-muted-foreground">Website didn’t load</span>}
                    </div>
                  </TD>
                  <TD>
                    {c.decision_maker ? (
                      <div className="min-w-0">
                        <div className="truncate text-sm">{c.decision_maker.full_name ?? 'General inbox'}</div>
                        <div className="truncate text-xs text-muted-foreground">{c.decision_maker.title ?? SENIORITY[c.decision_maker.seniority]}</div>
                      </div>
                    ) : (
                      <span className="text-xs text-muted-foreground">—</span>
                    )}
                  </TD>
                  <TD>
                    <EmailBadge status={c.email_status} />
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <div className="border-t px-4 py-2">
            <Pagination page={f.page} pageSize={f.page_size} total={q.data.total} onPage={(p) => setF((x) => ({ ...x, page: p }))} />
          </div>
        </Card>
      )}
      <CompanySheet appId={appId} id={open} write={write} onClose={() => setOpen(null)} />
    </>
  )
}

function CompanySheet({ appId, id, write, onClose }: { appId: string; id: string | null; write: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useProspectCompany(appId, id)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmExclude, setConfirmExclude] = useState(false)
  const c = q.data
  const api = prospectsApi(appId)
  const act = async (key: string, fn: () => Promise<unknown>, ok: string) => {
    setBusy(key)
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: pqk.all(appId) })
      toast.success(ok)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Sheet
      open={!!id}
      onOpenChange={(o) => !o && onClose()}
      title={c?.name ?? 'Company'}
      description={c ? [c.category, c.city, c.country].filter(Boolean).join(' · ') : undefined}
      footer={
        c &&
        write &&
        c.status !== 'excluded' && (
          <div className="flex w-full flex-wrap gap-2">
            {c.status === 'promoted' ? (
              <Button asChild variant="outline">
                <Link to={`/apps/${appId}/crm/companies/${c.crm_company_id}`}>Open in CRM</Link>
              </Button>
            ) : (
              <Button disabled={!!busy} onClick={() => act('promote', () => api.promote(c.id), `${c.name} added to the CRM`)} data-testid="promote">
                <Star /> Add to CRM
              </Button>
            )}
            <Button variant="outline" disabled={!!busy} onClick={() => act('research', () => api.research(c.id), 'Website checked again')}>
              <RefreshCw className={cn(busy === 'research' && 'animate-spin')} /> Research again
            </Button>
            <Button variant="ghost" className="ml-auto text-destructive" disabled={!!busy} onClick={() => setConfirmExclude(true)} data-testid="exclude">
              <ShieldBan /> Do not contact
            </Button>
          </div>
        )
      }
    >
      {!c ? (
        <LoadingRows rows={5} />
      ) : (
        <div className="min-w-0 space-y-6" data-testid="prospect-detail">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <FitScore score={c.fit_score} />
            {c.website && (
              <a href={c.website} target="_blank" rel="noreferrer noopener" className="flex min-w-0 max-w-full items-center gap-1 text-primary hover:underline">
                <Globe className="size-3.5 shrink-0" /> <span className="truncate">{c.domain}</span>
              </a>
            )}
            {c.rating !== null && (
              <span className="flex items-center gap-1 text-muted-foreground">
                <Star className="size-3.5 fill-amber-400 text-amber-400" /> {c.rating} ({c.reviews ?? 0})
              </span>
            )}
            {c.address && (
              <span className="flex items-center gap-1 text-muted-foreground">
                <MapPin className="size-3.5" /> {c.address}
              </span>
            )}
          </div>
          {c.description && <p className="text-sm text-muted-foreground">{c.description}</p>}
          {c.research_status !== 'done' && (
            <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
              {c.research_status === 'queued'
                ? 'Researching the website…'
                : c.research_status === 'challenged'
                  ? 'The website blocks automated visits, so we could not read it.'
                  : 'The website could not be loaded.'}
            </div>
          )}

          <section>
            <h3 className="mb-2 text-sm font-semibold">Decision makers</h3>
            {!c.people?.length ? (
              <p className="text-sm text-muted-foreground">Nobody is named on the website.</p>
            ) : (
              <ul className="space-y-2">
                {c.people.map((p) => (
                  <li key={p.id} className="rounded-lg border p-3" data-testid="prospect-person">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="font-medium">{p.full_name ?? 'General inbox'}</div>
                        <div className="text-xs text-muted-foreground">{[p.title, SENIORITY[p.seniority]].filter(Boolean).join(' · ')}</div>
                      </div>
                      <EmailBadge status={p.email_status} />
                    </div>
                    {p.email && (
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                        <Mail className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="min-w-0 break-all font-mono text-xs">{p.email}</span>
                        <span className="text-xs text-muted-foreground">{p.email_source === 'published' ? 'published on their site' : 'from their email pattern'}</span>
                        {write && p.email_status === 'guess' && p.status === 'new' && (
                          <Button size="sm" variant="outline" className="ml-auto" disabled={!!busy} onClick={() => act(`v${p.id}`, () => api.verify(p.id), 'Email checked')} data-testid="verify">
                            <BadgeCheck /> Verify
                          </Button>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold">What their website says</h3>
            {!c.signals?.length ? (
              <p className="text-sm text-muted-foreground">No signals found yet.</p>
            ) : (
              <ul className="divide-y rounded-lg border">
                {c.signals.map((s) => (
                  <li key={s.id} className="flex items-start gap-3 px-3 py-2 text-sm" data-testid="prospect-signal">
                    <div className="min-w-0 flex-1">
                      <div>{s.label}</div>
                      {s.value && s.code.startsWith('hiring') && <div className="truncate text-xs text-muted-foreground">{s.value}</div>}
                    </div>
                    {s.confidence < 0.8 && <Badge variant="secondary">Likely</Badge>}
                    {s.evidence_url && (
                      <a href={s.evidence_url} target="_blank" rel="noreferrer noopener" className="text-muted-foreground hover:text-foreground" aria-label="Source">
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
      <ConfirmDialog
        open={confirmExclude}
        onOpenChange={setConfirmExclude}
        title={`Never contact ${c?.domain ?? 'this company'}?`}
        description="The domain goes on your do-not-contact list: it is hidden here and skipped by every future search."
        confirmLabel="Do not contact"
        destructive
        loading={busy === 'exclude'}
        onConfirm={() =>
          c &&
          act('exclude', () => api.exclude(c.id), 'Added to do not contact').then(() => {
            setConfirmExclude(false)
            onClose() // it no longer shows in the list
          })
        }
      />
    </Sheet>
  )
}

// ------------------------------------------------------------------ searches

function SearchesTab({ appId, write, onNew, onRun }: { appId: string; write: boolean; onNew: () => void; onRun: () => void }) {
  const qc = useQueryClient()
  const q = useProspectSearches(appId)
  const [del, setDel] = useState<ProspectSearch | null>(null)
  const api = prospectsApi(appId)
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn()
      await qc.invalidateQueries({ queryKey: pqk.all(appId) })
      toast.success(ok)
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  if (q.isLoading) return <LoadingRows rows={3} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!q.data?.length)
    return <EmptyState icon={Radar} title="No searches yet" description="A search is your ideal customer: what they do, where, and who you want to reach." action={write ? <Button onClick={onNew}><Plus /> New search</Button> : undefined} />
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {q.data.map((s) => {
        const run = s.last_run
        return (
          <Card key={s.id} className="p-4" data-testid="search-card">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="font-semibold">{s.name}</div>
                <div className="mt-0.5 text-sm text-muted-foreground">
                  {s.criteria.keywords.join(', ')} in {s.criteria.locations.map((l) => [l.city, COUNTRY[l.country]].filter(Boolean).join(', ')).join('; ')}
                </div>
              </div>
              <Badge variant={s.status === 'active' ? 'success' : 'secondary'}>{s.status === 'active' ? (s.schedule === 'manual' ? 'Manual' : `Runs ${s.schedule}`) : 'Paused'}</Badge>
            </div>
            {s.criteria.titles.length > 0 && <div className="mt-2 text-xs text-muted-foreground">Looking for: {s.criteria.titles.join(', ')}</div>}
            <div className="mt-3 text-xs text-muted-foreground" data-testid="search-run">
              {run?.status === 'running'
                ? 'Running now…'
                : run
                  ? `${run.status === 'no_credit' ? 'Stopped: wallet empty' : run.status === 'failed' ? `Failed${run.error ? `: ${run.error}` : ''}` : `Last run found ${run.new_companies} new`} · ${timeAgo(run.started_at)}${run.simulated ? ' · simulated' : ''}`
                  : 'Not run yet'}
              {' · '}
              {s.companies_found} companies in total
            </div>
            {write && (
              <div className="mt-3 flex flex-wrap gap-2">
                <Button size="sm" disabled={run?.status === 'running'} onClick={() => act(() => api.run(s.id), 'Search started').then(onRun)} data-testid="run-search">
                  <Play /> Run now
                </Button>
                <Button size="sm" variant="outline" onClick={() => act(() => api.updateSearch(s.id, { status: s.status === 'active' ? 'paused' : 'active' }), s.status === 'active' ? 'Search paused' : 'Search resumed')}>
                  {s.status === 'active' ? <Pause /> : <Play />} {s.status === 'active' ? 'Pause' : 'Resume'}
                </Button>
                <Button size="sm" variant="ghost" className="ml-auto text-destructive" onClick={() => setDel(s)} aria-label={`Delete ${s.name}`}>
                  <Trash2 />
                </Button>
              </div>
            )}
          </Card>
        )
      })}
      <ConfirmDialog
        open={!!del}
        onOpenChange={(o) => !o && setDel(null)}
        title={`Delete “${del?.name}”?`}
        description="The search stops running. Companies it already found stay in your list."
        confirmLabel="Delete search"
        destructive
        onConfirm={() => del && act(() => api.deleteSearch(del.id), 'Search deleted').then(() => setDel(null))}
      />
    </div>
  )
}

// ------------------------------------------------------------------ new search

function NewSearchDialog({ appId, meta, onClose }: { appId: string; meta: ProspectsMeta; onClose: (created: boolean) => void }) {
  const qc = useQueryClient()
  const { app } = useWorkspace()
  const home = (['IN', 'AE', 'US'].includes(app?.default_country ?? '') ? app!.default_country : 'IN') as ProspectCountry
  const [name, setName] = useState('')
  const [keywords, setKeywords] = useState('')
  const [locations, setLocations] = useState<{ city: string; country: ProspectCountry }[]>([{ city: '', country: home }])
  const [titles, setTitles] = useState<string[]>(['Founder', 'Owner', 'CEO'])
  const [hiring, setHiring] = useState('')
  const [max, setMax] = useState(50)
  const [schedule, setSchedule] = useState<SearchInput['schedule']>('manual')
  const [source, setSource] = useState<SearchInput['source']>('auto')
  const [autoVerify, setAutoVerify] = useState(true)
  const [saving, setSaving] = useState(false)
  const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)
  const kw = list(keywords)
  const locs = locations.filter((l) => l.city.trim())
  const valid = name.trim() && kw.length > 0 && locs.length > 0
  const estimate = useMemo(() => max * meta.prices.company + (autoVerify ? max * meta.prices.verification : 0), [max, autoVerify, meta.prices])

  const save = async () => {
    setSaving(true)
    try {
      await prospectsApi(appId).createSearch({
        name: name.trim(),
        criteria: { keywords: kw, locations: locs.map((l) => ({ city: l.city.trim(), country: l.country })), titles, hiring: list(hiring) },
        source,
        max_per_run: max,
        schedule,
        auto_verify: autoVerify,
        run_now: true,
      })
      await qc.invalidateQueries({ queryKey: pqk.all(appId) })
      toast.success('Search started. Companies appear as they are found.')
      onClose(true)
    } catch (e) {
      toast.error(errorMessage(e))
      setSaving(false)
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose(false)}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>New prospect search</DialogTitle>
          <DialogDescription>Describe your ideal customer. Signalcraft finds matching companies, reads their websites and finds who to contact.</DialogDescription>
        </DialogHeader>
        <div className="grid max-h-[60vh] gap-4 overflow-y-auto pr-1">
          <Field label="Search name" htmlFor="ps-name">
            <Input id="ps-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Dentists in Pune" maxLength={120} />
          </Field>
          <Field label="What do they do?" htmlFor="ps-kw" hint="Business types or keywords, separated by commas, e.g. dentist, dental clinic">
            <Input id="ps-kw" value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="dentist, dental clinic" />
          </Field>
          <div>
            <div className="mb-1.5 text-sm font-medium">Where?</div>
            <div className="space-y-2">
              {locations.map((l, i) => (
                <div key={i} className="flex gap-2">
                  <Input aria-label={`City ${i + 1}`} value={l.city} placeholder="City, e.g. Pune" onChange={(e) => setLocations((ls) => ls.map((x, j) => (j === i ? { ...x, city: e.target.value } : x)))} />
                  <Select aria-label={`Country ${i + 1}`} className="w-44" value={l.country} onChange={(e) => setLocations((ls) => ls.map((x, j) => (j === i ? { ...x, country: e.target.value as ProspectCountry } : x)))}>
                    {(Object.keys(COUNTRY) as ProspectCountry[]).map((k) => (
                      <option key={k} value={k}>
                        {COUNTRY[k]}
                      </option>
                    ))}
                  </Select>
                  {locations.length > 1 && (
                    <Button variant="ghost" size="icon" aria-label="Remove location" onClick={() => setLocations((ls) => ls.filter((_, j) => j !== i))}>
                      <X />
                    </Button>
                  )}
                </div>
              ))}
              {locations.length < 10 && (
                <Button variant="outline" size="sm" onClick={() => setLocations((ls) => [...ls, { city: '', country: home }])}>
                  <Plus /> Add a city
                </Button>
              )}
            </div>
          </div>
          <div>
            <div className="mb-1.5 text-sm font-medium">Who do you want to reach?</div>
            <div className="flex flex-wrap gap-1.5">
              {meta.title_presets.map((t) => {
                const on = titles.includes(t)
                return (
                  <button
                    key={t}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setTitles((x) => (on ? x.filter((y) => y !== t) : [...x, t]))}
                    className={cn('rounded-full border px-2.5 py-1 text-xs transition', on ? 'border-primary bg-accent text-accent-foreground' : 'hover:bg-muted')}
                  >
                    {t}
                  </button>
                )
              })}
            </div>
          </div>
          <Field label="Hiring for (optional)" htmlFor="ps-hiring" hint="Rank companies higher when they are hiring for these roles, e.g. marketing, sales">
            <Input id="ps-hiring" value={hiring} onChange={(e) => setHiring(e.target.value)} placeholder="marketing, sales" />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Companies per run" htmlFor="ps-max">
              <Select id="ps-max" value={String(max)} onChange={(e) => setMax(Number(e.target.value))}>
                {[10, 25, 50, 100, 200].map((n) => (
                  <option key={n} value={n}>
                    Up to {n}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Run" htmlFor="ps-schedule">
              <Select id="ps-schedule" value={schedule} onChange={(e) => setSchedule(e.target.value as SearchInput['schedule'])}>
                <option value="manual">When I click Run</option>
                <option value="daily">Every day</option>
                <option value="weekly">Every week</option>
              </Select>
            </Field>
            <Field label="Data source" htmlFor="ps-source">
              <Select id="ps-source" value={source} onChange={(e) => setSource(e.target.value as SearchInput['source'])}>
                <option value="auto">Automatic</option>
                <option value="osm">OpenStreetMap (free)</option>
                <option value="dataforseo" disabled={meta.live && !meta.sources.dataforseo}>
                  Google Maps listings
                </option>
              </Select>
            </Field>
          </div>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={autoVerify} onChange={(e) => setAutoVerify(e.target.checked)} aria-label="Verify emails automatically" />
            <span>
              Verify the best email at each company automatically
              <span className="block text-xs text-muted-foreground">Only verified addresses are safe to contact.</span>
            </span>
          </label>
          <div className="rounded-md bg-muted/50 px-3 py-2 text-sm" data-testid="search-estimate">
            {meta.live ? (
              <>
                Up to <strong>{formatMoney(estimate, meta.currency)}</strong> per run ({formatMoney(meta.prices.company, meta.currency)} per company
                {autoVerify ? `, ${formatMoney(meta.prices.verification, meta.currency)} per verified email` : ''}), paid from your wallet.
              </>
            ) : (
              <>Simulation mode: sample companies, nothing is charged.</>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onClose(false)}>
            Cancel
          </Button>
          <Button disabled={!valid || saving} onClick={save} data-testid="start-search">
            <Radar /> {saving ? 'Starting…' : 'Find companies'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ do not contact

function ExclusionsTab({ appId, write }: { appId: string; write: boolean }) {
  const qc = useQueryClient()
  const q = useExclusions(appId)
  const [value, setValue] = useState('')
  const api = prospectsApi(appId)
  const add = async () => {
    try {
      await api.addExclusion(value.trim())
      setValue('')
      await qc.invalidateQueries({ queryKey: pqk.all(appId) })
      toast.success('Added to do not contact')
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  return (
    <div className="max-w-2xl space-y-4">
      <p className="text-sm text-muted-foreground">Domains and addresses here are never shown as prospects or contacted. A domain covers its subdomains. Add existing customers, partners and anyone who asked not to be contacted.</p>
      {write && (
        <div className="flex gap-2">
          <Input aria-label="Domain or email" placeholder="acme.com or name@acme.com" value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && value.trim() && add()} />
          <Button disabled={!value.trim()} onClick={add}>
            <ShieldBan /> Add
          </Button>
        </div>
      )}
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : !q.data?.length ? (
        <p className="text-sm text-muted-foreground">Nobody is on the list yet.</p>
      ) : (
        <Card className="divide-y">
          {q.data.map((x) => (
            <div key={x.id} className="flex items-center gap-3 px-4 py-2 text-sm" data-testid="exclusion-row">
              <Badge variant="secondary">{x.kind === 'domain' ? 'Domain' : 'Email'}</Badge>
              <span className="font-mono text-xs">{x.value}</span>
              {x.reason && <span className="truncate text-xs text-muted-foreground">{x.reason}</span>}
              {write && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="ml-auto"
                  aria-label={`Remove ${x.value}`}
                  onClick={async () => {
                    await api.deleteExclusion(x.id)
                    await qc.invalidateQueries({ queryKey: pqk.all(appId) })
                  }}
                >
                  <Trash2 />
                </Button>
              )}
            </div>
          ))}
        </Card>
      )}
    </div>
  )
}
