/** Prospects: find companies that fit your ideal customer from free open data (OpenStreetMap, Wikidata, GeoNames,
 * Overture), read their public websites politely, see who decides and how to reach them (every value with its
 * source), then add the best ones to the CRM. Missing values show as "Not Found"; nothing is invented. */
import { type ReactNode, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  BadgeCheck,
  Building2,
  Download,
  ExternalLink,
  Eraser,
  Globe,
  Mail,
  MapPin,
  Phone,
  Pause,
  Loader2,
  Play,
  Plus,
  Radar,
  RefreshCw,
  Search,
  Send,
  ShieldBan,
  Star,
  Trash2,
  UserRound,
} from 'lucide-react'
import { errorMessage } from '@/api/client'
import {
  type CompanyFilters,
  type EmailStatus,
  type FieldSource,
  pqk,
  type ProspectCompany,
  type ProspectFact,
  type ProspectSearch,
  prospectsApi,
  searchPending,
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
import { ConfirmDialog } from '@/components/ui/dialog'
import { Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Sheet } from '@/components/ui/sheet'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Tooltip } from '@/components/ui/tooltip'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, timeAgo } from '@/lib/utils'
import { downloadFile } from '@/lib/download'
import { ENROLLMENT_STATUS } from '@/api/outreach'
import { MailboxesTab } from './outreach/MailboxesTab'
import { ResultsTab } from './outreach/ResultsTab'
import { AddToSequenceDialog, SequencesTab } from './outreach/SequencesTab'
import { NewSearchDialog, QuickStart } from './NewSearchDialog'
import { COUNTRY } from './searchOptions'
import { SearchProgress } from './SearchProgress'


// Free checks only (syntax, disposable list, mail servers): no mailbox is ever probed, so the best is "Domain OK".
const EMAIL_BADGE: Record<EmailStatus, { label: string; variant: 'success' | 'warning' | 'secondary' | 'destructive'; hint: string }> = {
  valid_domain: { label: 'Domain OK', variant: 'success', hint: 'Published address; its domain receives email (MX records). Mailboxes are never probed.' },
  role: { label: 'Shared inbox', variant: 'secondary', hint: 'A shared address such as info@ or sales@ on a domain that receives email.' },
  pattern_guess: { label: 'Pattern guess', variant: 'warning', hint: "Built from the person's name and the company's address pattern. Not found on the website." },
  unchecked: { label: 'Not checked', variant: 'secondary', hint: 'Automatic checks were off for this search. Check it for free.' },
  no_mx: { label: 'No mail server', variant: 'destructive', hint: 'The domain has no mail servers, so this address cannot receive email.' },
  invalid_syntax: { label: 'Invalid', variant: 'destructive', hint: 'Not a valid email address.' },
  disposable: { label: 'Disposable', variant: 'destructive', hint: 'A throw-away email provider.' },
  none: { label: 'Not Found', variant: 'secondary', hint: 'No business email was found.' },
  // Older rows (from the paid verifiers that were removed)
  verified: { label: 'Verified', variant: 'success', hint: 'Checked by a verifier before the free checks.' },
  risky: { label: 'Risky', variant: 'warning', hint: 'Catch-all or unknown.' },
  guess: { label: 'Not verified', variant: 'secondary', hint: 'Not checked.' },
  unknown: { label: 'Unknown', variant: 'warning', hint: 'Unknown.' },
  invalid: { label: 'Invalid', variant: 'destructive', hint: 'Undeliverable.' },
}

const NOT_FOUND = 'Not Found'

const RESEARCH: Record<ProspectCompany['research_status'], { label: string; tone: string }> = {
  queued: { label: 'Queued', tone: 'text-muted-foreground' },
  crawling: { label: 'Crawling…', tone: 'text-muted-foreground' },
  done: { label: 'Done', tone: 'text-emerald-600' },
  blocked: { label: 'Blocked by robots.txt', tone: 'text-amber-600' },
  no_website: { label: 'No website found', tone: 'text-muted-foreground' },
  unreachable: { label: 'Website didn’t load', tone: 'text-amber-600' },
  challenged: { label: 'Bot check: not read', tone: 'text-amber-600' },
  failed: { label: 'Failed', tone: 'text-destructive' },
}

const SOURCE_NAME: Record<string, string> = {
  osm: 'OpenStreetMap',
  wikidata: 'Wikidata',
  overture: 'Overture Maps',
  geonames: 'GeoNames',
  website: 'Company website',
  website_guess: 'Company website (confirmed by its homepage)',
  pattern: 'Email pattern (guess)',
  simulated: 'Sample data',
  dataforseo: 'Google Maps listings (older data)',
  greenhouse: 'Greenhouse job board',
  lever: 'Lever job board',
  ashby: 'Ashby job board',
  workable: 'Workable job board',
}


function sourceText(fs: { source: string; url?: string | null; method?: string | null; at?: string | null; found_at?: string | null }) {
  const when = fs.at ?? fs.found_at
  return [SOURCE_NAME[fs.source] ?? fs.source, fs.method ? `(${fs.method.replace(/_/g, ' ')})` : '', when ? `· ${timeAgo(when)}` : '', fs.url ? `· ${fs.url}` : ''].filter(Boolean).join(' ')
}

/** A value with its source on hover, or "Not Found". */
function Sourced({ value, source, href }: { value: ReactNode; source?: FieldSource | null; href?: string | null }) {
  if (value === null || value === undefined || value === '') return <span className="text-muted-foreground" data-testid="not-found">{NOT_FOUND}</span>
  const body = href ? (
    <a href={href} target="_blank" rel="noreferrer noopener" className="break-all text-primary hover:underline">
      {value}
    </a>
  ) : (
    <span className="break-words">{value}</span>
  )
  if (!source) return body
  return (
    <Tooltip content={<span className="max-w-xs break-all">Source: {sourceText(source)}</span>}>
      <span className="cursor-help underline decoration-dotted underline-offset-2" tabIndex={0}>
        {body}
      </span>
    </Tooltip>
  )
}

const SENIORITY: Record<string, string> = { owner: 'Owner / founder', exec: 'Leadership', manager: 'Manager', other: 'Team', inbox: 'General inbox' }

export function EmailBadge({ status }: { status: EmailStatus }) {
  const b = EMAIL_BADGE[status] ?? EMAIL_BADGE.none
  return (
    <Tooltip content={b.hint}>
      <span tabIndex={0}>
        <Badge variant={b.variant} data-testid="email-status">
          {b.label}
        </Badge>
      </span>
    </Tooltip>
  )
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

const TABS = ['companies', 'searches', 'sequences', 'results', 'mailboxes', 'exclusions']

export function ProspectsPage() {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const write = can('prospects.write')
  const qc = useQueryClient()
  const searches = useProspectSearches(appId)
  // After starting a search, keep checking for a while: the run starts in the background after the request.
  const [watchUntil, setWatchUntil] = useState(0)
  const [watchStartedAt, setWatchStartedAt] = useState(0)
  const [, setTick] = useState(0)
  useEffect(() => {
    if (!watchUntil) return
    const t = setInterval(() => (Date.now() > watchUntil ? setWatchUntil(0) : setTick((n) => n + 1)), 2000)
    return () => clearInterval(t)
  }, [watchUntil])
  const watch = () => {
    setWatchStartedAt(Date.now())
    setWatchUntil(Date.now() + 20_000)
  }
  const running = !!searches.data?.some(searchPending)
  const meta = useProspectsMeta(appId, running || watchUntil > 0)
  // "Researching…" only while work really is in progress (not during the watch window).
  const busy = running || (meta.data?.counts.queued ?? 0) > 0
  // New companies, research or verifications: reload the list (it may have loaded before the run started).
  const progress = meta.data ? `${meta.data.counts.companies}/${meta.data.counts.researched}/${meta.data.counts.verified_emails}/${meta.data.counts.promoted}` : ''
  useEffect(() => {
    if (progress) void qc.invalidateQueries({ queryKey: [...pqk.all(appId), 'companies'] })
  }, [progress, appId, qc])
  // ?tab= opens a tab directly (notifications link to ?tab=mailboxes).
  const [params, setParams] = useSearchParams()
  const tab = TABS.includes(params.get('tab') ?? '') ? params.get('tab')! : 'companies'
  const setTab = (t: string) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p)
        if (t === 'companies') n.delete('tab')
        else n.set('tab', t)
        return n
      },
      { replace: true },
    )
  const [creating, setCreating] = useState<string[] | null>(null)
  const c = meta.data?.counts

  return (
    <>
      <PageHeader
        title="Prospects"
        description="Find companies that fit your ideal customer, learn about them from their websites, and reach the person who decides."
        actions={
          write && (
            <Button onClick={() => setCreating([])} data-testid="new-search">
              <Plus /> New search
            </Button>
          )
        }
      />
      {meta.data && !meta.data.live && (
        <div className="mb-5 rounded-lg border border-warning-border bg-warning-soft px-4 py-2.5 text-sm text-warning-strong" data-testid="prospects-simulated">
          <strong>Sample data.</strong> Searches return made-up sample companies on <code>.example</code> websites and nothing is charged. Live searches use
          free open data (OpenStreetMap, Wikidata, GeoNames, Overture Maps) and the companies’ own public websites once the platform turns them on.
        </div>
      )}
      <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5" data-testid="prospect-kpis">
        <StatCard label="Companies" value={c?.companies ?? '—'} icon={Building2} hint={busy ? 'Researching…' : `${c?.researched ?? 0} researched`} />
        <StatCard label="Decision makers" value={c?.decision_makers ?? '—'} icon={UserRound} hint="Named on their sites" />
        <StatCard label="Business emails" value={c?.verified_emails ?? '—'} icon={BadgeCheck} hint="Published, domain receives email" tone="success" />
        <StatCard label="Added to CRM" value={c?.promoted ?? '—'} icon={Star} hint="Companies" />
        <StatCard label="Searches" value={searches.data?.length ?? '—'} icon={Radar} hint={running ? 'Running now' : 'Saved profiles'} />
      </div>
      <SearchProgress searches={searches.data} meta={meta.data} watchStartedAt={watchUntil ? watchStartedAt : 0} onShowCompanies={() => setTab('companies')} />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="companies">Companies</TabsTrigger>
          <TabsTrigger value="searches">Searches</TabsTrigger>
          <TabsTrigger value="sequences" data-testid="sequences-tab">Sequences</TabsTrigger>
          <TabsTrigger value="results" data-testid="results-tab">Results</TabsTrigger>
          <TabsTrigger value="mailboxes" data-testid="mailboxes-tab">Mailboxes</TabsTrigger>
          <TabsTrigger value="exclusions">Do not contact</TabsTrigger>
        </TabsList>
        <TabsContent value="companies" className="mt-4">
          <CompaniesTab appId={appId} searches={searches.data ?? []} busy={busy} write={write} onNew={(k) => setCreating(k ?? [])} />
        </TabsContent>
        <TabsContent value="searches" className="mt-4">
          <SearchesTab appId={appId} write={write} onNew={() => setCreating([])} onRun={watch} />
        </TabsContent>
        <TabsContent value="sequences" className="mt-4">
          <SequencesTab appId={appId} write={write} />
        </TabsContent>
        <TabsContent value="results" className="mt-4">
          <ResultsTab appId={appId} initialSequence={params.get('sequence') ?? undefined} />
        </TabsContent>
        <TabsContent value="mailboxes" className="mt-4">
          <MailboxesTab appId={appId} />
        </TabsContent>
        <TabsContent value="exclusions" className="mt-4">
          <ExclusionsTab appId={appId} write={write} />
        </TabsContent>
      </Tabs>
      {creating && meta.data && (
        <NewSearchDialog
          appId={appId}
          meta={meta.data}
          preset={creating}
          onClose={(created) => {
            setCreating(null)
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

function CompaniesTab({ appId, searches, busy, write, onNew }: { appId: string; searches: ProspectSearch[]; busy: boolean; write: boolean; onNew: (keywords?: string[]) => void }) {
  const { can } = useWorkspace()
  const canExport = can('audience.export')
  const [f, setF] = useState<CompanyFilters>({ page: 1, page_size: 25 })
  const [open, setOpen] = useState<string | null>(null)
  const [exporting, setExporting] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [adding, setAdding] = useState(false)
  const q = useProspectCompanies(appId, f, busy)
  const set = (patch: Partial<CompanyFilters>) => {
    setF((x) => ({ ...x, page: 1, ...patch }))
    setSelected([])
  }
  const pageIds = (q.data?.items ?? []).filter((c) => c.status !== 'excluded').map((c) => c.id)
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.includes(id))
  const doExport = async (format: 'csv' | 'xlsx') => {
    setExporting(format)
    try {
      await downloadFile(prospectsApi(appId).exportUrl(format, f), `prospects.${format}`)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setExporting(null)
    }
  }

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
          <option value="valid_domain">Domain OK</option>
          <option value="role">Shared inbox</option>
          <option value="pattern_guess">Pattern guess</option>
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
        {write && selected.length > 0 && (
          <Button size="sm" className={cn(!busy && 'ml-auto')} onClick={() => setAdding(true)} data-testid="add-to-sequence">
            <Send /> Add {selected.length} to sequence
          </Button>
        )}
        {canExport && !!q.data?.total && (
          <div className={cn('flex gap-2', !busy && !(write && selected.length) && 'ml-auto')}>
            <Button size="sm" variant="outline" disabled={!!exporting} onClick={() => doExport('csv')} data-testid="export-csv">
              <Download /> CSV
            </Button>
            <Button size="sm" variant="outline" disabled={!!exporting} onClick={() => doExport('xlsx')} data-testid="export-xlsx">
              <Download /> Excel
            </Button>
          </div>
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
          description={searches.length ? 'Try other filters, or run a search again.' : 'Who do you sell to? Pick a business type to start. Lead Orbit finds matching companies, who runs them and how to reach them.'}
          action={write && !searches.length ? <QuickStart onPick={(k) => onNew(k)} /> : undefined}
        />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <THead>
              <TR>
                {write && (
                  <TH className="w-8">
                    <Checkbox
                      aria-label="Select all on this page"
                      checked={allOnPage}
                      onChange={(e) => setSelected((xs) => (e.target.checked ? [...new Set([...xs, ...pageIds])] : xs.filter((x) => !pageIds.includes(x))))}
                    />
                  </TH>
                )}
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
                  {write && (
                    <TD className="w-8" onClick={(e) => e.stopPropagation()}>
                      <Checkbox
                        aria-label={`Select ${c.name}`}
                        disabled={c.status === 'excluded'}
                        checked={selected.includes(c.id)}
                        onChange={(e) => setSelected((xs) => (e.target.checked ? [...xs, c.id] : xs.filter((x) => x !== c.id)))}
                      />
                    </TD>
                  )}
                  <TD>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      {c.status === 'promoted' && <Badge variant="success">In CRM</Badge>}
                      {c.status === 'excluded' && <Badge variant="destructive">Excluded</Badge>}
                      {c.outreach && (
                        <Tooltip content={`Sequence: ${c.outreach.sequence}`}>
                          <Badge variant={ENROLLMENT_STATUS[c.outreach.status]?.variant ?? 'secondary'} data-testid="outreach-status">
                            <Send className="size-3" /> {ENROLLMENT_STATUS[c.outreach.status]?.label ?? c.outreach.status}
                          </Badge>
                        </Tooltip>
                      )}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {c.domain ?? 'Website: Not Found'}
                      {c.city ? ` · ${c.city}` : ''}
                      {c.source === 'simulated' && ' · sample'}
                    </div>
                  </TD>
                  <TD>
                    {c.research_status === 'queued' || c.research_status === 'crawling' ? (
                      <span className="text-xs text-muted-foreground" data-testid="crawl-status">
                        {RESEARCH[c.research_status].label}
                      </span>
                    ) : (
                      <>
                        <FitScore score={c.fit_score} />
                        {c.research_status !== 'done' && (
                          <div className={cn('mt-0.5 text-[11px]', RESEARCH[c.research_status]?.tone)} data-testid="crawl-status">
                            {RESEARCH[c.research_status]?.label ?? c.research_status}
                          </div>
                        )}
                      </>
                    )}
                  </TD>
                  <TD className="hidden lg:table-cell">
                    <div className="flex max-w-xs flex-wrap gap-1">
                      {(c.signal_labels ?? []).slice(0, 3).map((s) => (
                        <Badge key={s} variant="outline" className="text-[11px]">
                          {s}
                        </Badge>
                      ))}
                    </div>
                  </TD>
                  <TD>
                    {c.decision_maker ? (
                      <div className="min-w-0">
                        <div className="truncate text-sm">{c.decision_maker.full_name ?? 'General inbox'}</div>
                        <div className="truncate text-xs text-muted-foreground">{c.decision_maker.title ?? SENIORITY[c.decision_maker.seniority]}</div>
                      </div>
                    ) : (
                      <span className="text-xs text-muted-foreground">{NOT_FOUND}</span>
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
      {adding && (
        <AddToSequenceDialog
          appId={appId}
          companyIds={selected}
          onClose={(added) => {
            setAdding(false)
            if (added) setSelected([])
          }}
        />
      )}
    </>
  )
}

function CompanySheet({ appId, id, write, onClose }: { appId: string; id: string | null; write: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useProspectCompany(appId, id)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmExclude, setConfirmExclude] = useState(false)
  const [confirmErase, setConfirmErase] = useState(false)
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
  const facts = (kind: ProspectFact['kind']) => (c?.facts ?? []).filter((f) => f.kind === kind)
  const fs = c?.field_sources ?? {}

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
            <Button variant="outline" disabled={!!busy} onClick={() => act('research', () => api.research(c.id), 'Reading the website again…')}>
              <RefreshCw className={cn(busy === 'research' && 'animate-spin')} /> Research again
            </Button>
            <Button variant="ghost" className="ml-auto text-destructive" disabled={!!busy} onClick={() => setConfirmExclude(true)} data-testid="exclude">
              <ShieldBan /> Do not contact
            </Button>
            <Button variant="ghost" className="text-destructive" disabled={!!busy} onClick={() => setConfirmErase(true)} data-testid="erase">
              <Eraser /> Erase
            </Button>
          </div>
        )
      }
    >
      {!c ? (
        <LoadingRows rows={5} />
      ) : (
        <div className="min-w-0 space-y-6" data-testid="prospect-detail">
          {c.source === 'simulated' && (
            <div className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">Sample data: this company is made up for the simulation.</div>
          )}
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <FitScore score={c.fit_score} />
            {c.logo_url && <img src={c.logo_url} alt="" className="h-6 max-w-24 object-contain" referrerPolicy="no-referrer" />}
            {c.rating !== null && (
              <span className="flex items-center gap-1 text-muted-foreground">
                <Star className="size-3.5 fill-amber-400 text-amber-400" /> {c.rating} ({c.reviews ?? 0})
              </span>
            )}
          </div>
          {c.description && <p className="text-sm text-muted-foreground">{c.description}</p>}
          {c.research_status !== 'done' && (
            <div className="rounded-md border bg-muted/40 px-3 py-2 text-sm text-muted-foreground" data-testid="crawl-note">
              {c.research_status === 'queued' || c.research_status === 'crawling'
                ? 'Reading the website…'
                : c.research_status === 'challenged'
                  ? 'The website shows a bot check or needs a sign-in, so it was not read (we never work around these).'
                  : c.research_status === 'blocked'
                    ? 'The website’s robots.txt asks crawlers not to read it, so we didn’t.'
                    : c.research_status === 'no_website'
                      ? 'No website was found in the open data, and no likely domain had a homepage naming this business.'
                      : c.research_error || 'The website could not be loaded.'}
            </div>
          )}

          <section>
            <h3 className="mb-2 text-sm font-semibold">Company</h3>
            <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1.5 text-sm" data-testid="company-fields">
              <dt className="flex items-center gap-1 text-muted-foreground"><Globe className="size-3.5" /> Website</dt>
              <dd className="min-w-0"><Sourced value={c.domain} href={c.website} source={fs.website} /></dd>
              <dt className="flex items-center gap-1 text-muted-foreground"><Phone className="size-3.5" /> Phone</dt>
              <dd><Sourced value={c.phone && c.phone_valid !== false ? `${c.phone}${c.phone_type ? ` (${c.phone_type.replace(/_/g, ' ')})` : ''}` : null} source={fs.phone} /></dd>
              <dt className="flex items-center gap-1 text-muted-foreground"><MapPin className="size-3.5" /> Address</dt>
              <dd><Sourced value={c.address} source={fs.address} /></dd>
              <dt className="text-muted-foreground">Category</dt>
              <dd><Sourced value={c.category} source={fs.category} /></dd>
              <dt className="text-muted-foreground">Industry</dt>
              <dd><Sourced value={c.industry} source={fs.industry} /></dd>
              <dt className="text-muted-foreground">Employees</dt>
              <dd><Sourced value={c.employees?.toLocaleString()} source={fs.employees} /></dd>
              <dt className="text-muted-foreground">Social</dt>
              <dd className="flex min-w-0 flex-wrap gap-x-3">
                {facts('social').length ? facts('social').map((f) => <Sourced key={f.id} value={f.label ?? 'profile'} href={f.value} source={f as unknown as FieldSource} />) : <Sourced value={null} />}
              </dd>
              <dt className="text-muted-foreground">Website read</dt>
              <dd className={RESEARCH[c.research_status]?.tone}>
                {RESEARCH[c.research_status]?.label ?? c.research_status}
                {c.crawl_pages ? <span className="text-muted-foreground"> · {c.crawl_pages} page{c.crawl_pages === 1 ? '' : 's'}</span> : null}
                {c.researched_at && <span className="text-muted-foreground"> · {timeAgo(c.researched_at)}</span>}
              </dd>
            </dl>
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold">Decision makers</h3>
            {!c.people?.length ? (
              <p className="text-sm text-muted-foreground">{NOT_FOUND}: nobody is named with a job title on the public pages read.</p>
            ) : (
              <ul className="space-y-2">
                {c.people.map((p) => (
                  <li key={p.id} className="rounded-lg border p-3" data-testid="prospect-person">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="font-medium">
                          {p.full_name ? <Sourced value={p.full_name} source={{ source: 'website', url: p.source_url, method: p.method, at: p.found_at }} /> : 'General inbox'}
                          {p.linkedin_url && (
                            <a href={p.linkedin_url} target="_blank" rel="noreferrer noopener" className="ml-2 text-xs font-normal text-primary hover:underline">
                              LinkedIn
                            </a>
                          )}
                        </div>
                        <div className="text-xs text-muted-foreground">{[p.title, SENIORITY[p.seniority]].filter(Boolean).join(' · ')}</div>
                      </div>
                      <EmailBadge status={p.email_status} />
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
                      <Mail className="size-3.5 shrink-0 text-muted-foreground" />
                      {p.email ? (
                        <>
                          <span className="min-w-0 break-all font-mono text-xs">{p.email}</span>
                          {p.email_source === 'published' ? (
                            <Sourced value="published on their site" href={p.email_source_url} source={{ source: 'website', url: p.email_source_url, method: null, at: p.found_at }} />
                          ) : (
                            <span className="text-xs text-warning-strong">guess from their email pattern, not found on the site</span>
                          )}
                        </>
                      ) : (
                        <span className="text-xs text-muted-foreground">{NOT_FOUND}</span>
                      )}
                      {write && p.email && p.status === 'new' && (
                        <Button size="sm" variant="outline" className="ml-auto" disabled={!!busy} onClick={() => act(`v${p.id}`, () => api.verify(p.id), 'Email checked')} data-testid="verify">
                          <BadgeCheck /> Check
                        </Button>
                      )}
                      {write && (
                        <Button size="icon" variant="ghost" aria-label={`Erase ${p.full_name ?? p.email ?? 'person'}`} disabled={!!busy} onClick={() => act(`e${p.id}`, () => api.erasePerson(p.id), 'Erased and added to do not contact')}>
                          <Eraser />
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold">Contact details found</h3>
            {!facts('email').length && !facts('phone').length ? (
              <p className="text-sm text-muted-foreground">{NOT_FOUND}</p>
            ) : (
              <ul className="divide-y rounded-lg border text-sm" data-testid="contact-facts">
                {[...facts('email'), ...facts('phone')].map((f) => (
                  <li key={f.id} className="flex items-center gap-2 px-3 py-1.5">
                    {f.kind === 'email' ? <Mail className="size-3.5 text-muted-foreground" /> : <Phone className="size-3.5 text-muted-foreground" />}
                    <Sourced value={f.value} source={f as unknown as FieldSource} />
                    {f.kind === 'email' && f.status && <span className="ml-auto"><EmailBadge status={f.status as EmailStatus} /></span>}
                    {f.kind === 'phone' && f.label && <span className="ml-auto text-xs text-muted-foreground">{f.label.replace(/_/g, ' ')}</span>}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold">Hiring</h3>
            {!facts('job').length && !facts('careers').length ? (
              <p className="text-sm text-muted-foreground">{NOT_FOUND}</p>
            ) : (
              <ul className="space-y-1 text-sm" data-testid="jobs">
                {facts('careers').map((f) => (
                  <li key={f.id}>
                    Careers page: <Sourced value={f.value} href={f.value} source={f as unknown as FieldSource} />
                  </li>
                ))}
                {facts('job').map((f) => (
                  <li key={f.id}>
                    <Sourced value={f.value} source={f as unknown as FieldSource} />
                    <span className="text-xs text-muted-foreground">
                      {f.label ? ` · ${f.label}` : ''}
                      {typeof f.detail?.date_posted === 'string' ? ` · posted ${f.detail.date_posted}` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="mb-2 text-sm font-semibold">Lead score: {c.fit_score} of 100</h3>
            {!c.score_breakdown?.length ? (
              <p className="text-sm text-muted-foreground">Scored after the website is read.</p>
            ) : (
              <ul className="divide-y rounded-lg border text-sm" data-testid="score-breakdown">
                {c.score_breakdown.map((r) => (
                  <li key={r.code} className="flex items-start gap-3 px-3 py-1.5">
                    <div className="min-w-0 flex-1">
                      <div>{r.label}</div>
                      <div className="truncate text-xs text-muted-foreground">{r.detail}</div>
                    </div>
                    <span className={cn('tabular-nums text-xs font-semibold', r.points === 0 && 'text-muted-foreground')}>
                      {r.points}/{r.max}
                    </span>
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

          <section className="text-xs text-muted-foreground" data-testid="attribution">
            <div>
              Sources:{' '}
              {c.sources
                .map((x) => SOURCE_NAME[x.source] ?? x.source)
                .filter((v, i, a) => a.indexOf(v) === i)
                .join(', ')}
            </div>
            {c.attribution.map((a) => (
              <div key={a}>{a}</div>
            ))}
          </section>
        </div>
      )}
      <ConfirmDialog
        open={confirmExclude}
        onOpenChange={setConfirmExclude}
        title={`Never contact ${c?.domain ?? c?.name ?? 'this company'}?`}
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
      <ConfirmDialog
        open={confirmErase}
        onOpenChange={setConfirmErase}
        title={`Erase everything about ${c?.name ?? 'this company'}?`}
        description="All collected data (people, emails, phones, sources) is deleted. Its website stays on do-not-contact so it is never collected again. Records already added to the CRM are not affected."
        confirmLabel="Erase"
        destructive
        loading={busy === 'erase'}
        onConfirm={() =>
          c &&
          act('erase', () => api.eraseCompany(c.id), 'Erased').then(() => {
            setConfirmErase(false)
            onClose()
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
            {s.criteria.size && <div className="mt-1 text-xs text-muted-foreground">Company size: {s.criteria.size} employees</div>}
            {!!run?.stats?.notes?.length && (
              <div className="mt-1 text-xs text-muted-foreground" data-testid="search-notes">
                {run.stats.notes.join(' · ')}
              </div>
            )}
            <div className="mt-3 text-xs text-muted-foreground" data-testid="search-run">
              {run?.status === 'running'
                ? (
                    <span className="inline-flex items-center gap-1.5 font-medium text-primary">
                      <span className="relative flex size-2">
                        <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary/60" />
                        <span className="relative inline-flex size-2 rounded-full bg-primary" />
                      </span>
                      Searching now…
                    </span>
                  )
                : run
                  ? `${run.status === 'no_credit' ? 'Stopped: wallet empty' : run.status === 'plan_limit' ? 'Stopped: the Starter plan allows 100 new prospects a month' : run.status === 'failed' ? `Failed${run.error ? `: ${run.error}` : ''}` : `Last run found ${run.new_companies} new`} · ${timeAgo(run.started_at)}${run.simulated ? ' · simulated' : ''}`
                  : 'Not run yet'}
              {' · '}
              {s.companies_found} companies in total
            </div>
            {write && (
              <div className="mt-3 flex flex-wrap gap-2">
                <Button size="sm" disabled={run?.status === 'running'} onClick={() => act(() => api.run(s.id), 'Search started').then(onRun)} data-testid="run-search">
                  {run?.status === 'running' ? <Loader2 className="animate-spin" /> : <Play />} {run?.status === 'running' ? 'Running…' : 'Run now'}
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
