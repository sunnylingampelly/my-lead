import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  AlertTriangle,
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  CirclePause,
  CirclePlay,
  Building2,
  CalendarCheck,
  Download,
  FileBarChart,
  Inbox,
  LayoutTemplate,
  LogOut,
  MessagesSquare,
  Pencil,
  PhoneCall,
  ReceiptIndianRupee,
  Plus,
  Trophy,
  UserPlus,
  Users,
  Wallet,
} from 'lucide-react'
import {
  agencyApi,
  aqk,
  type BudgetMode,
  type ClientLifecycleAction,
  type ClientRow,
  type ClientsDashboard,
  type SetupResult,
  useClients,
  useStatement,
  useTemplates,
} from '@/api/agency'
import { errorMessage } from '@/api/client'
import { qk } from '@/api/queries'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { StatCard } from '@/components/audience'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatMoney } from '@/lib/money'
import { APP_COLORS, cn, timeAgo } from '@/lib/utils'
import { ClientReportDialog } from './ClientReportDialog'
import { SaveTemplateDialog, SetupSummary, TemplatesCard } from './TemplatesCard'
import { BillClientDialog, HandoverDialog } from './TransferDialogs'

/** What a client row's buttons open. */
interface RowHandlers {
  onEdit: (r: ClientRow) => void
  onReport: (r: ClientRow) => void
  onSaveTemplate: (r: ClientRow) => void
  onBill: (r: ClientRow) => void
  onHandover: (r: ClientRow) => void
  onLifecycle: (r: ClientRow, action: ClientLifecycleAction) => void
}

const CHANNEL_LABEL: Record<string, string> = {
  email: 'Email',
  voice: 'Calls',
  whatsapp: 'WhatsApp',
  chat: 'Chat',
  ai: 'AI',
  prospects: 'Prospects',
  fees: 'Monthly fees',
  other: 'Other',
}
const channelLabel = (k: string) => CHANNEL_LABEL[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, ' ')

const thisMonth = () => new Date().toISOString().slice(0, 7)

function lastMonths(n: number) {
  const out: { value: string; label: string }[] = []
  const d = new Date()
  d.setUTCDate(1)
  for (let i = 0; i < n; i++) {
    out.push({
      value: d.toISOString().slice(0, 7),
      label: d.toLocaleDateString(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' }),
    })
    d.setUTCMonth(d.getUTCMonth() - 1)
  }
  return out
}

export function ClientsPage() {
  const { orgId = '' } = useParams()
  const { org, canOrg } = useWorkspace()
  const q = useClients(orgId, !!org?.is_agency && canOrg('agency.read'))
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<ClientRow | null>(null)
  const [reporting, setReporting] = useState<ClientRow | null>(null)
  const [templating, setTemplating] = useState<ClientRow | null>(null)
  const [billing, setBilling] = useState<ClientRow | null>(null)
  const [handing, setHanding] = useState<ClientRow | null>(null)
  const lifecycle = useLifecycle(orgId)
  const handlers: RowHandlers = {
    onEdit: setEditing,
    onReport: setReporting,
    onSaveTemplate: setTemplating,
    onBill: setBilling,
    onHandover: setHanding,
    onLifecycle: lifecycle.ask,
  }

  if (org && (!org.is_agency || !canOrg('agency.read'))) {
    return (
      <div className="mx-auto max-w-6xl">
        <PageHeader title="Clients" description="Run your clients' lead generation from one place." />
        <Card>
          <EmptyState
            icon={Building2}
            title={org.is_agency ? "You don't have access to the Clients dashboard" : 'Clients is part of the Agency plan'}
            description={
              org.is_agency
                ? 'Ask an owner or admin of this organization for access.'
                : 'Give each client their own workspace, invite them to log in, set a monthly budget for each one and see every client on one screen.'
            }
            action={
              !org.is_agency && canOrg('billing.read') ? (
                <Button asChild>
                  <Link to={`/orgs/${orgId}/billing`}>See the Agency plan</Link>
                </Button>
              ) : undefined
            }
          />
        </Card>
      </div>
    )
  }

  const d = q.data
  const canManage = !!d?.can_manage
  const full = d ? d.limits.applications !== null && d.usage.applications >= d.limits.applications : false

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <PageHeader
        title="Clients"
        description="Every client's leads, conversations and spend on one screen."
        actions={
          canManage ? (
            <Button onClick={() => setAdding(true)} disabled={full} title={full ? 'You have used every client workspace on your plan' : undefined} data-testid="add-client">
              <Plus /> Add client
            </Button>
          ) : undefined
        }
      />

      {q.isLoading ? (
        <Card>
          <LoadingRows rows={5} />
        </Card>
      ) : q.isError || !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <>
          <Totals d={d} />
          {full && canManage && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning-border bg-warning-soft px-4 py-3 text-sm text-warning-strong">
              <span>You're using all {d.limits.applications} workspaces on your plan. Add more client workspaces from Billing.</span>
              <Button asChild size="sm" variant="outline">
                <Link to={`/orgs/${orgId}/billing`}>Change client workspaces</Link>
              </Button>
            </div>
          )}
          <ClientList
            voice={d.voice_enabled !== false}
            title="Clients"
            description={`${d.clients.length} client workspace${d.clients.length === 1 ? '' : 's'}${
              d.limits.client_logins !== null ? ` · ${d.usage.client_logins} of ${d.limits.client_logins} client logins used` : ''
            }`}
            rows={d.clients}
            currency={d.currency}
            canManage={canManage}
            on={handlers}
            empty={
              <EmptyState
                icon={UserPlus}
                title="Add your first client"
                description="Each client gets their own workspace with separate leads, forms, inboxes and numbers. You can invite them to log in and set a monthly budget."
                action={
                  canManage ? (
                    <Button onClick={() => setAdding(true)} disabled={full}>
                      <Plus /> Add client
                    </Button>
                  ) : undefined
                }
              />
            }
          />
          {d.own.length > 0 && (
            <ClientList
              voice={d.voice_enabled !== false}
              title="Your own workspaces"
              description="Workspaces for your agency itself. They don't count as clients."
              rows={d.own}
              currency={d.currency}
              canManage={canManage}
              on={handlers}
            />
          )}
          {!!d.archived?.length && <ArchivedCard rows={d.archived} canManage={canManage} on={handlers} busyId={lifecycle.busyId} />}
          <TemplatesCard orgId={orgId} canManage={canManage} workspaces={[...d.clients, ...d.own]} />
          <StatementCard orgId={orgId} />
        </>
      )}

      {canManage && d && <AddClientDialog open={adding} onOpenChange={setAdding} orgId={orgId} currency={d.currency} />}
      {canManage && d && <EditClientDialog row={editing} onClose={() => setEditing(null)} orgId={orgId} currency={d.currency} />}
      {canManage && d && <ClientReportDialog orgId={orgId} client={reporting} currency={d.currency} onClose={() => setReporting(null)} />}
      {canManage && <SaveTemplateDialog orgId={orgId} source={templating} onClose={() => setTemplating(null)} />}
      {canManage && d && <BillClientDialog orgId={orgId} client={billing} currency={d.currency} onClose={() => setBilling(null)} />}
      {canManage && <HandoverDialog orgId={orgId} client={handing} onClose={() => setHanding(null)} />}
      {canManage && lifecycle.dialog}
    </div>
  )
}

const LIFECYCLE_DONE: Record<ClientLifecycleAction, string> = {
  pause: 'paused',
  resume: 'resumed',
  archive: 'archived',
  restore: 'restored',
}

const KIND_LABEL: Record<string, string> = {
  email: 'email campaign',
  whatsapp: 'WhatsApp broadcast',
  voice: 'AI call campaign',
  outreach: 'cold email sequence',
  workflows: 'workflow',
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** Pause, resume, archive and restore a client. Pausing and archiving ask first; resuming and restoring don't. */
function useLifecycle(orgId: string) {
  const qc = useQueryClient()
  const [asking, setAsking] = useState<{ row: ClientRow; action: 'pause' | 'archive' } | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)

  const run = async (row: ClientRow, action: ClientLifecycleAction) => {
    setBusyId(row.id)
    try {
      const r = await agencyApi.lifecycle(orgId, row.id, action)
      await Promise.all([qc.invalidateQueries({ queryKey: aqk.clients(orgId) }), qc.invalidateQueries({ queryKey: qk.apps(orgId) })])
      const counts = Object.entries(r.paused ?? r.resumed ?? {}).map(([k, n]) => plural(n, KIND_LABEL[k] ?? k))
      toast.success(`${row.name} ${LIFECYCLE_DONE[action]}`, { description: counts.length ? `${action === 'pause' || action === 'archive' ? 'Paused' : 'Restarted'}: ${counts.join(', ')}.` : undefined })
      if (r.not_resumed?.length) {
        toast.warning(`${plural(r.not_resumed.length, 'item')} couldn't restart`, {
          description: r.not_resumed.map((x) => `${x.name ?? KIND_LABEL[x.kind] ?? x.kind}: ${x.reason}`).join(' · '),
          duration: 15000,
        })
      }
      setAsking(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusyId(null)
    }
  }

  const ask = (row: ClientRow, action: ClientLifecycleAction) =>
    action === 'pause' || action === 'archive' ? setAsking({ row, action }) : void run(row, action)

  const dialog = (
    <ConfirmDialog
      open={!!asking}
      onOpenChange={(o) => !o && setAsking(null)}
      title={asking ? `${asking.action === 'pause' ? 'Pause' : 'Archive'} ${asking.row.name}?` : ''}
      confirmLabel={asking?.action === 'archive' ? 'Archive client' : 'Pause client'}
      destructive={asking?.action === 'archive'}
      loading={!!asking && busyId === asking.row.id}
      onConfirm={() => asking && void run(asking.row, asking.action)}
      description={
        asking?.action === 'archive' ? (
          <ul className="list-disc space-y-1 pl-5">
            <li>Everything that sends stops, and the workspace becomes read only. You can still open and export it.</li>
            <li>Its forms, chat and booking pages stop taking new leads, and client reports stop.</li>
            <li>It no longer counts toward your plan's client workspaces.</li>
            <li>It is deleted with all its data 90 days after archiving, unless you restore it. We remind you a week before.</li>
          </ul>
        ) : (
          <ul className="list-disc space-y-1 pl-5">
            <li>Sending campaigns, cold email sequences and workflows pause. Scheduled campaigns wait until you resume.</li>
            <li>Forms, chat, booking pages and lead sources keep collecting leads, and your team can still reply.</li>
            <li>Resume restarts exactly what was running. It still counts as a client workspace on your plan.</li>
          </ul>
        )
      }
    />
  )

  return { ask, dialog, busyId }
}

function ArchivedCard({ rows, canManage, on, busyId }: { rows: ClientRow[]; canManage: boolean; on: RowHandlers; busyId: string | null }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Archived clients</CardTitle>
        <CardDescription>Read only and not counted toward your plan. Each is deleted 90 days after archiving unless you restore it.</CardDescription>
      </CardHeader>
      <CardContent className="divide-y p-0">
        {rows.map((r) => (
          <div key={r.id} className="flex flex-wrap items-center justify-between gap-3 px-6 py-3" data-testid={`archived-row-${r.id}`}>
            <ClientName r={r} />
            <div className="flex items-center gap-3">
              {r.deletes_on && (
                <span className="text-xs text-muted-foreground">
                  Deleted on {new Date(r.deletes_on).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}
                </span>
              )}
              {canManage && (
                <Button size="sm" variant="outline" loading={busyId === r.id} onClick={() => on.onLifecycle(r, 'restore')}>
                  <ArchiveRestore /> Restore
                </Button>
              )}
              <Button asChild variant="ghost" size="icon" aria-label={`Open ${r.name}`} title="Open (read only)">
                <Link to={`/apps/${r.id}`}>
                  <ArrowUpRight />
                </Link>
              </Button>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function Totals({ d }: { d: ClientsDashboard }) {
  const t = d.totals
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <StatCard label="Leads, last 7 days" value={t.leads_7d.toLocaleString()} hint={`${t.leads_30d.toLocaleString()} in 30 days`} icon={Users} />
      <StatCard
        label="Waiting for a reply"
        value={t.waiting_conversations.toLocaleString()}
        hint="Chats handed to a person"
        icon={MessagesSquare}
        tone={t.waiting_conversations > 0 ? 'warning' : 'default'}
      />
      <StatCard label="Spend this month" value={formatMoney(t.spend_month, d.currency)} hint="Across all clients" icon={Wallet} />
      <StatCard
        label="Need attention"
        value={t.needs_attention.toLocaleString()}
        hint={`of ${t.clients} client${t.clients === 1 ? '' : 's'}`}
        icon={AlertTriangle}
        tone={t.needs_attention > 0 ? 'warning' : 'success'}
      />
    </div>
  )
}

function ClientList({
  title,
  description,
  rows,
  currency,
  canManage,
  on,
  empty,
  voice = true,
}: {
  title: string
  description: string
  rows: ClientRow[]
  currency: string
  canManage: boolean
  on: RowHandlers
  /** AI calls switched on (VOICE_ENABLED): off, the Calls column and tile are left out. */
  voice?: boolean
  empty?: React.ReactNode
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      {rows.length === 0 ? (
        empty
      ) : (
        <>
          {/* Wide screens: one row per client. */}
          <div className="hidden overflow-x-auto lg:block">
            <Table>
              <THead>
                <TR>
                  <TH>Client</TH>
                  <TH className="text-right">Leads 7d</TH>
                  <TH className="text-right">Waiting</TH>
                  <TH className="text-right">Bookings 30d</TH>
                  {voice && <TH className="text-right">Calls 30d</TH>}
                  <TH className="text-right">Won 30d</TH>
                  <TH className="w-56">Spend this month</TH>
                  <TH className="w-40" />
                </TR>
              </THead>
              <TBody>
                {rows.map((r) => (
                  <TR key={r.id} data-testid={`client-row-${r.id}`}>
                    <TD>
                      <ClientName r={r} />
                      <Flags r={r} className="mt-1.5" />
                    </TD>
                    <TD className="text-right tabular-nums">{r.leads_7d}</TD>
                    <TD className={cn('text-right tabular-nums', r.waiting_conversations > 0 && 'font-medium text-warning-strong')}>{r.waiting_conversations}</TD>
                    <TD className="text-right tabular-nums">{r.bookings_30d}</TD>
                    {voice && <TD className="text-right tabular-nums">{r.calls_30d}</TD>}
                    <TD className="text-right tabular-nums">
                      {r.deals_won_30d}
                      {r.deals_won_30d > 0 && r.won_currency && (
                        <div className="text-xs text-muted-foreground">{formatMoney(r.won_value_30d, r.won_currency)}</div>
                      )}
                    </TD>
                    <TD>
                      <Spend r={r} currency={currency} />
                    </TD>
                    <TD>
                      <RowActions r={r} canManage={canManage} on={on} />
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
          {/* Narrow screens: a card per client. */}
          <CardContent className="grid gap-3 lg:hidden">
            {rows.map((r) => (
              <div key={r.id} className="rounded-lg border p-4">
                <div className="flex items-start justify-between gap-3">
                  <ClientName r={r} />
                  <RowActions r={r} canManage={canManage} on={on} />
                </div>
                <Flags r={r} className="mt-2" />
                <dl className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
                  <Mini icon={Users} label="Leads 7d" value={r.leads_7d} />
                  <Mini icon={Inbox} label="Waiting" value={r.waiting_conversations} />
                  <Mini icon={CalendarCheck} label="Bookings" value={r.bookings_30d} />
                  {voice && <Mini icon={PhoneCall} label="Calls" value={r.calls_30d} />}
                  <Mini icon={Trophy} label="Won" value={r.deals_won_30d} />
                </dl>
                <div className="mt-3">
                  <Spend r={r} currency={currency} />
                </div>
              </div>
            ))}
          </CardContent>
        </>
      )}
    </Card>
  )
}

function Mini({ icon: Icon, label, value }: { icon: React.ComponentType<{ className?: string }>; label: string; value: number }) {
  return (
    <div className="rounded-md bg-muted/60 px-2 py-1.5">
      <dt className="flex items-center justify-center gap-1 text-muted-foreground">
        <Icon className="size-3" /> {label}
      </dt>
      <dd className="mt-0.5 text-sm font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

function ClientName({ r }: { r: ClientRow }) {
  return (
    <div className="flex min-w-0 items-start gap-2.5">
      <span className={cn('mt-1.5 size-2.5 shrink-0 rounded-full', APP_COLORS[r.color] ?? 'bg-primary')} aria-hidden />
      <div className="min-w-0">
        <Link to={`/apps/${r.id}`} className="block truncate font-medium hover:underline">
          {r.name}
        </Link>
        <div className="truncate text-xs text-muted-foreground">
          {[r.client_company, r.last_lead_at ? `last lead ${timeAgo(r.last_lead_at)}` : 'no leads yet'].filter(Boolean).join(' · ')}
          {r.kind === 'client' && r.client_logins > 0 && ` · ${r.client_logins} login${r.client_logins === 1 ? '' : 's'}`}
        </div>
      </div>
    </div>
  )
}

function Flags({ r, className }: { r: ClientRow; className?: string }) {
  if (r.flags.length === 0) return null
  return (
    <div className={cn('flex flex-wrap gap-1', className)}>
      {r.flags.map((f) => (
        <Badge key={f.key} variant={f.level === 'error' ? 'destructive' : f.level === 'warning' ? 'warning' : 'secondary'}>
          {f.label}
        </Badge>
      ))}
    </div>
  )
}

function Spend({ r, currency }: { r: ClientRow; currency: string }) {
  const b = r.budget
  if (!b) {
    return (
      <div className="text-sm">
        <span className="font-medium tabular-nums">{formatMoney(r.spend_month, currency)}</span>
        <span className="ml-1 text-xs text-muted-foreground">no budget</span>
      </div>
    )
  }
  const pct = Math.min(100, b.percent)
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium tabular-nums">{formatMoney(b.spent, currency)}</span>
        <span className="text-xs text-muted-foreground">
          of {formatMoney(b.budget, currency)}
          {b.mode === 'stop' ? ' (hard stop)' : ''}
        </span>
      </div>
      <div
        className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuenow={Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`${r.name} budget used`}
      >
        <div
          className={cn('h-full rounded-full', b.reached ? 'bg-destructive' : b.percent >= 80 ? 'bg-warning' : 'bg-primary')}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  )
}

function RowActions({ r, canManage, on }: { r: ClientRow; canManage: boolean; on: RowHandlers }) {
  return (
    <div className="flex items-center justify-end gap-1">
      {canManage && (
        <>
          <Button variant="ghost" size="icon" onClick={() => on.onEdit(r)} aria-label={`Edit ${r.name}`} title="Edit details and budget">
            <Pencil />
          </Button>
          <Button variant="ghost" size="icon" onClick={() => on.onReport(r)} aria-label={`Client report for ${r.name}`} title="Client report">
            <FileBarChart />
          </Button>
          <Button variant="ghost" size="icon" onClick={() => on.onSaveTemplate(r)} aria-label={`Save ${r.name} as a template`} title="Save as template">
            <LayoutTemplate />
          </Button>
          {r.kind === 'client' && (
            <>
              <Button variant="ghost" size="icon" onClick={() => on.onBill(r)} aria-label={`Bill ${r.name}`} title="Bill client">
                <ReceiptIndianRupee />
              </Button>
              {r.client_status === 'paused' ? (
                <Button variant="ghost" size="icon" onClick={() => on.onLifecycle(r, 'resume')} aria-label={`Resume ${r.name}`} title="Resume client">
                  <CirclePlay />
                </Button>
              ) : (
                <>
                  <Button variant="ghost" size="icon" onClick={() => on.onHandover(r)} aria-label={`Hand ${r.name} over`} title="Hand over to the client">
                    <LogOut />
                  </Button>
                  <Button variant="ghost" size="icon" onClick={() => on.onLifecycle(r, 'pause')} aria-label={`Pause ${r.name}`} title="Pause client">
                    <CirclePause />
                  </Button>
                </>
              )}
              <Button variant="ghost" size="icon" onClick={() => on.onLifecycle(r, 'archive')} aria-label={`Archive ${r.name}`} title="Archive client">
                <Archive />
              </Button>
            </>
          )}
        </>
      )}
      <Button asChild variant="ghost" size="icon" aria-label={`Open ${r.name}`} title="Open workspace">
        <Link to={`/apps/${r.id}`}>
          <ArrowUpRight />
        </Link>
      </Button>
    </div>
  )
}

/** A money amount typed by a person: blank means no budget. */
function parseBudget(v: string): number | null | 'bad' {
  const s = v.trim().replace(/,/g, '')
  if (!s) return null
  const n = Number(s)
  return Number.isFinite(n) && n >= 0 ? Math.round(n * 100) / 100 : 'bad'
}

function BudgetFields({
  id,
  budget,
  setBudget,
  mode,
  setMode,
  currency,
  error,
}: {
  id: string
  budget: string
  setBudget: (v: string) => void
  mode: BudgetMode
  setMode: (m: BudgetMode) => void
  currency: string
  error?: string
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label={`Monthly budget (${currency})`} htmlFor={`${id}-budget`} error={error} hint="Leave blank for no budget. Resets on the 1st (UTC).">
        <Input id={`${id}-budget`} inputMode="decimal" placeholder="No budget" value={budget} onChange={(e) => setBudget(e.target.value)} />
      </Field>
      <Field
        label="When the budget is used up"
        htmlFor={`${id}-mode`}
        hint={mode === 'stop' ? 'Paid sending pauses for this client until next month or a higher budget.' : 'You get an alert at 80% and 100%; nothing stops.'}
      >
        <Select id={`${id}-mode`} value={mode} onChange={(e) => setMode(e.target.value as BudgetMode)}>
          <option value="warn">Alert me only</option>
          <option value="stop">Alert me and pause spending</option>
        </Select>
      </Field>
    </div>
  )
}

function AddClientDialog({ open, onOpenChange, orgId, currency }: { open: boolean; onOpenChange: (o: boolean) => void; orgId: string; currency: string }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [company, setCompany] = useState('')
  const [email, setEmail] = useState('')
  const [budget, setBudget] = useState('')
  const [mode, setMode] = useState<BudgetMode>('warn')
  const [invite, setInvite] = useState(true)
  const [start, setStart] = useState('') // '' blank, 't:<template id>' or 'p:<setup pack key>'
  const [busy, setBusy] = useState(false)
  const [tried, setTried] = useState(false)
  const [created, setCreated] = useState<{ id: string; name: string; setup: SetupResult } | null>(null)
  const tq = useTemplates(orgId, open)

  const parsed = parseBudget(budget)
  const nameError = name.trim().length < 2 ? 'Give the client a name (at least 2 characters).' : undefined
  const emailError = invite && !/^\S+@\S+\.\S+$/.test(email.trim()) ? 'Enter the email address to invite.' : undefined
  const budgetError = parsed === 'bad' ? 'Enter an amount, or leave it blank.' : undefined

  const reset = () => {
    setName('')
    setCompany('')
    setEmail('')
    setBudget('')
    setMode('warn')
    setInvite(true)
    setStart('')
    setTried(false)
    setCreated(null)
  }

  const submit = async () => {
    setTried(true)
    if (nameError || emailError || budgetError) return
    setBusy(true)
    try {
      const r = await agencyApi.create(orgId, {
        name: name.trim(),
        client_company: company.trim() || null,
        client_contact_email: email.trim() || null,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        budget_monthly: parsed === 'bad' ? null : parsed,
        budget_mode: mode,
        invite,
        template_id: start.startsWith('t:') ? start.slice(2) : null,
        setup_pack: start.startsWith('p:') ? start.slice(2) : null,
      })
      await Promise.all([qc.invalidateQueries({ queryKey: aqk.clients(orgId) }), qc.invalidateQueries({ queryKey: qk.apps(orgId) })])
      toast.success(invite ? `${r.name} added and an invitation sent to ${email.trim()}` : `${r.name} added`)
      if (r.setup && r.setup.todo.length > 0) {
        setCreated({ id: r.id, name: r.name, setup: r.setup }) // show what was set up and what to connect
        return
      }
      onOpenChange(false)
      reset()
      navigate(`/apps/${r.id}`)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        onOpenChange(o)
        if (!o) reset()
      }}
    >
      <DialogContent className="sm:max-w-lg">
        {created ? (
          <>
            <DialogHeader>
              <DialogTitle>{created.name} is set up</DialogTitle>
              <DialogDescription>A few things can't be copied from a template and need connecting for this client.</DialogDescription>
            </DialogHeader>
            <SetupSummary
              result={created.setup}
              onNavigate={() => {
                onOpenChange(false)
                reset()
              }}
            />
            <DialogFooter>
              <Button
                onClick={() => {
                  const id = created.id
                  onOpenChange(false)
                  reset()
                  navigate(`/apps/${id}`)
                }}
              >
                Open the workspace
              </Button>
            </DialogFooter>
          </>
        ) : (
        <>
        <DialogHeader>
          <DialogTitle>Add a client</DialogTitle>
          <DialogDescription>The client gets their own workspace. Its leads, inboxes and numbers are kept apart from your other clients.</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <Field label="Workspace name" htmlFor="client-name" error={tried ? nameError : undefined}>
            <Input id="client-name" autoFocus placeholder="e.g. Alpha Dental" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Company (optional)" htmlFor="client-company">
              <Input id="client-company" placeholder="Legal or trading name" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} />
            </Field>
            <Field label={invite ? 'Client email' : 'Client email (optional)'} htmlFor="client-email" error={tried ? emailError : undefined}>
              <Input id="client-email" type="email" placeholder="owner@client.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
          </div>
          <label className="flex items-start gap-2.5 rounded-md border p-3 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-primary" checked={invite} onChange={(e) => setInvite(e.target.checked)} data-testid="client-invite" />
            <span>
              <span className="font-medium">Invite the client to log in</span>
              <span className="block text-xs text-muted-foreground">
                They see only this workspace: leads, deals, inbox, bookings and reports. They can't see billing, your team or other clients.
              </span>
            </span>
          </label>
          <Field
            label="Start from"
            htmlFor="client-start"
            hint={start.startsWith('t:') ? 'Copies the setup only: no contacts, conversations or connected accounts. Workflows start switched off.' : undefined}
          >
            <Select id="client-start" value={start} onChange={(e) => setStart(e.target.value)} data-testid="client-start">
              <option value="">A blank workspace</option>
              {!!tq.data?.templates.length && (
                <optgroup label="Your templates">
                  {tq.data.templates.map((t) => (
                    <option key={t.id} value={`t:${t.id}`}>
                      {t.name}
                    </option>
                  ))}
                </optgroup>
              )}
              {!!tq.data?.setup_packs.length && (
                <optgroup label="Industry setups">
                  {tq.data.setup_packs.map((p) => (
                    <option key={p.key} value={`p:${p.key}`}>
                      {p.label}
                    </option>
                  ))}
                </optgroup>
              )}
            </Select>
          </Field>
          <BudgetFields id="add" budget={budget} setBudget={setBudget} mode={mode} setMode={setMode} currency={currency} error={tried ? budgetError : undefined} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={busy} data-testid="client-create">
              Add client
            </Button>
          </DialogFooter>
        </form>
        </>
        )}
      </DialogContent>
    </Dialog>
  )
}

function EditClientDialog({ row, onClose, orgId, currency }: { row: ClientRow | null; onClose: () => void; orgId: string; currency: string }) {
  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">{row && <EditClientForm key={row.id} row={row} onClose={onClose} orgId={orgId} currency={currency} />}</DialogContent>
    </Dialog>
  )
}

function EditClientForm({ row, onClose, orgId, currency }: { row: ClientRow; onClose: () => void; orgId: string; currency: string }) {
  const qc = useQueryClient()
  const [kind, setKind] = useState(row.kind)
  const [company, setCompany] = useState(row.client_company ?? '')
  const [email, setEmail] = useState(row.client_contact_email ?? '')
  const [budget, setBudget] = useState(row.budget ? String(row.budget.budget) : '')
  const [mode, setMode] = useState<BudgetMode>(row.budget?.mode ?? 'warn')
  const [markup, setMarkup] = useState(row.markup_pct != null ? String(row.markup_pct) : '')
  const [retainer, setRetainer] = useState(row.retainer_amount != null ? String(row.retainer_amount) : '')
  const [busy, setBusy] = useState(false)
  const parsed = parseBudget(budget)
  const markupValue = parseBudget(markup)
  const retainerValue = parseBudget(retainer)
  const markupError = markupValue === 'bad' || (typeof markupValue === 'number' && markupValue > 1000) ? 'Enter a percentage from 0 to 1000, or leave it blank.' : undefined
  const retainerError = retainerValue === 'bad' ? 'Enter an amount, or leave it blank.' : undefined
  const emailError = email.trim() && !/^\S+@\S+\.\S+$/.test(email.trim()) ? 'Enter a valid email, or leave it blank.' : undefined
  const budgetError = parsed === 'bad' ? 'Enter an amount, or leave it blank.' : undefined

  const save = async () => {
    if (emailError || budgetError || markupError || retainerError) return
    setBusy(true)
    try {
      await agencyApi.update(orgId, row.id, {
        kind,
        client_company: company.trim() || null,
        client_contact_email: email.trim() || null,
        budget_monthly: parsed === 'bad' ? null : parsed,
        budget_mode: mode,
        markup_pct: markupValue === 'bad' ? null : markupValue,
        retainer_amount: retainerValue === 'bad' ? null : retainerValue,
      })
      await qc.invalidateQueries({ queryKey: aqk.clients(orgId) })
      toast.success(`${row.name} updated`)
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <DialogHeader>
        <DialogTitle>Edit {row.name}</DialogTitle>
        <DialogDescription>
          Spent so far this month: {formatMoney(row.spend_month, currency)}. Rename the workspace or change its logins from the workspace's settings.
        </DialogDescription>
      </DialogHeader>
      <Field label="This workspace is" htmlFor="edit-kind" hint={kind === 'own' ? "Your agency's own workspace. It isn't counted as a client." : undefined}>
        <Select id="edit-kind" value={kind} onChange={(e) => setKind(e.target.value as ClientRow['kind'])}>
          <option value="client">A client's workspace</option>
          <option value="own">Our own workspace</option>
        </Select>
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Company" htmlFor="edit-company">
          <Input id="edit-company" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} />
        </Field>
        <Field label="Client email" htmlFor="edit-email" error={emailError}>
          <Input id="edit-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
      </div>
      <BudgetFields id="edit" budget={budget} setBudget={setBudget} mode={mode} setMode={setMode} currency={currency} error={budgetError} />
      {kind === 'client' && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Markup on usage (%)" htmlFor="edit-markup" hint="Added to what the client's usage cost you when you bill them." error={markupError}>
            <Input id="edit-markup" inputMode="decimal" value={markup} onChange={(e) => setMarkup(e.target.value)} placeholder="0" />
          </Field>
          <Field label={`Monthly retainer (${currency})`} htmlFor="edit-retainer" hint="A fixed fee on every bill." error={retainerError}>
            <Input id="edit-retainer" inputMode="decimal" value={retainer} onChange={(e) => setRetainer(e.target.value)} placeholder="None" />
          </Field>
        </div>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" loading={busy}>
          Save
        </Button>
      </DialogFooter>
    </form>
  )
}

function StatementCard({ orgId }: { orgId: string }) {
  const months = useMemo(() => lastMonths(12), [])
  const [month, setMonth] = useState(thisMonth())
  const q = useStatement(orgId, month)
  const s = q.data
  const channels = useMemo(() => {
    const keys = new Set<string>()
    s?.rows.forEach((r) => Object.keys(r.by_channel).forEach((k) => keys.add(k)))
    return [...keys].sort((a, b) => (a === 'fees' ? 1 : b === 'fees' ? -1 : a.localeCompare(b)))
  }, [s])

  const downloadCsv = () => {
    if (!s) return
    const esc = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)
    const lines = [
      ['Workspace', 'Company', 'Type', ...channels.map(channelLabel), `Total (${s.currency})`].map(esc).join(','),
      ...s.rows.map((r) =>
        [r.name, r.client_company ?? '', r.kind === 'client' ? 'Client' : 'Own', ...channels.map((c) => (r.by_channel[c] ?? 0).toFixed(2)), r.total.toFixed(2)]
          .map((v) => esc(String(v)))
          .join(','),
      ),
    ]
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `client-statement-${s.month}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <CardTitle>Monthly statement</CardTitle>
          <CardDescription>What each workspace cost from your wallet, by channel, so you can bill your clients.</CardDescription>
        </div>
        <div className="flex items-center gap-2">
          <Select aria-label="Month" value={month} onChange={(e) => setMonth(e.target.value)} className="w-44">
            {months.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </Select>
          <Button variant="outline" size="sm" onClick={downloadCsv} disabled={!s || s.rows.length === 0}>
            <Download /> CSV
          </Button>
        </div>
      </CardHeader>
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError || !s ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : s.rows.length === 0 ? (
        <EmptyState icon={Wallet} title="Nothing spent this month" description="Charges made for a client workspace show up here." />
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <THead>
              <TR>
                <TH>Workspace</TH>
                {channels.map((c) => (
                  <TH key={c} className="text-right">
                    {channelLabel(c)}
                  </TH>
                ))}
                <TH className="text-right">Total</TH>
              </TR>
            </THead>
            <TBody>
              {s.rows.map((r) => (
                <TR key={r.id}>
                  <TD>
                    <span className="font-medium">{r.name}</span>
                    {r.kind === 'own' && (
                      <Badge variant="secondary" className="ml-2">
                        Own
                      </Badge>
                    )}
                    {r.client_company && <div className="text-xs text-muted-foreground">{r.client_company}</div>}
                  </TD>
                  {channels.map((c) => (
                    <TD key={c} className="text-right tabular-nums text-muted-foreground">
                      {r.by_channel[c] ? formatMoney(r.by_channel[c], s.currency) : '–'}
                    </TD>
                  ))}
                  <TD className="text-right font-medium tabular-nums">{formatMoney(r.total, s.currency)}</TD>
                </TR>
              ))}
              <TR>
                <TD className="font-semibold">Total</TD>
                {channels.map((c) => (
                  <TD key={c} />
                ))}
                <TD className="text-right font-semibold tabular-nums">{formatMoney(s.total, s.currency)}</TD>
              </TR>
            </TBody>
          </Table>
        </div>
      )}
    </Card>
  )
}
