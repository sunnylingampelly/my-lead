/** WhatsApp > Broadcasts (Pro): one approved template to many people who opted in. The list, the editor (template,
 *  variables, audience, live estimate and readiness, send now or schedule) and the report (stats, recipients). */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { AlertTriangle, CalendarClock, CheckCircle2, Megaphone, Pause, Play, Plus, Send, Sparkles, Trash2, XCircle } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { useApprovedTemplates, useWhatsAppStatus, whatsappApi, wqk } from '@/api/whatsapp'
import { EmptyState, ErrorState, FullPageSpinner, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { DateTimePicker } from '@/components/ui/date-picker'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatCount } from '@/lib/regions'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import type { WaAudience, WaCampaign, WaCampaignStatus, WaVariables } from '@/types/whatsapp'
import { AudiencePicker, audienceFromParams, money, SaveIndicator } from '../email/campaignKit'
import { NotConnected, PhonePreview, StatusTicks, VariableMapper, WhatsAppOff } from './components'
import { CATEGORY_LABEL, defaultVariables, MESSAGE_STATUS_LABEL, previewValues, templatePreviewProps, variablesComplete } from './format'

const STATUS: Record<WaCampaignStatus, { label: string; variant: 'secondary' | 'warning' | 'success' | 'destructive' | 'outline' | 'default' }> = {
  draft: { label: 'Draft', variant: 'secondary' },
  scheduled: { label: 'Scheduled', variant: 'default' },
  queued: { label: 'Starting', variant: 'warning' },
  sending: { label: 'Sending', variant: 'warning' },
  paused: { label: 'Paused', variant: 'warning' },
  completed: { label: 'Sent', variant: 'success' },
  cancelled: { label: 'Cancelled', variant: 'outline' },
  failed: { label: 'Failed', variant: 'destructive' },
}
const ACTIVE: WaCampaignStatus[] = ['queued', 'sending', 'paused']
const FINAL: WaCampaignStatus[] = ['completed', 'cancelled', 'failed']

const EXCLUDED_LABEL: Record<string, string> = {
  no_opt_in: 'Haven’t opted in to WhatsApp',
  opted_out: 'Opted out (replied STOP)',
  no_phone: 'No phone number',
  landline: 'Landline number',
  blocked: 'Blocked contacts',
}

function CampaignStatusBadge({ status }: { status: WaCampaignStatus }) {
  const s = STATUS[status] ?? { label: status, variant: 'outline' as const }
  return <Badge variant={s.variant}>{s.label}</Badge>
}

/** Shared page frame: switched-off and not-connected states. */
function useGate() {
  const { app } = useWorkspace()
  const enabled = !!app?.whatsapp_enabled
  const status = useWhatsAppStatus(app!.id, enabled)
  return { enabled, status }
}

// ------------------------------------------------------------------ list

export function WhatsAppCampaignsPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const navigate = useNavigate()
  const { enabled, status } = useGate()
  const list = useQuery({
    queryKey: wqk.campaigns(appId),
    queryFn: () => whatsappApi(appId).campaigns({ limit: 100 }),
    enabled: enabled && !!status.data?.connected,
    refetchInterval: (q) => (q.state.data?.items.some((c) => ACTIVE.includes(c.status)) ? 5000 : false),
  })
  const [creating, setCreating] = useState(false)

  if (!enabled) return <WhatsAppOff />
  if (status.isLoading) return <FullPageSpinner />
  if (status.isError) return <ErrorState error={status.error} onRetry={() => status.refetch()} />
  const connected = !!status.data?.connected

  const create = async () => {
    setCreating(true)
    try {
      const c = await whatsappApi(appId).createCampaign({ name: `Broadcast ${new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}` })
      navigate(`/apps/${appId}/whatsapp/campaigns/${c.id}`)
    } catch (e) {
      // A Starter plan gets PLAN_FEATURE: the upgrade dialog explains it (this toast is then skipped).
      toast.error(errorMessage(e))
    } finally {
      setCreating(false)
    }
  }

  return (
    <div>
      <PageHeader
        title="WhatsApp broadcasts"
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            Send an approved template to everyone who opted in.
            <Badge>
              <Sparkles className="size-3" /> Pro
            </Badge>
          </span>
        }
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'WhatsApp', to: `/apps/${appId}/whatsapp` }, { label: 'Broadcasts' }]}
        actions={
          connected &&
          can('campaigns.write') && (
            <Button onClick={create} loading={creating} data-testid="wa-new-campaign">
              <Plus /> New broadcast
            </Button>
          )
        }
      />
      <Card>
        {!connected ? (
          <NotConnected what="broadcasts" />
        ) : list.isLoading ? (
          <LoadingRows />
        ) : list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        ) : !list.data?.items.length ? (
          <EmptyState
            icon={Megaphone}
            title="No broadcasts yet"
            description="Send an offer or an update to everyone who opted in to WhatsApp. You’ll need an approved template first."
            action={
              can('campaigns.write') && (
                <Button onClick={create} loading={creating}>
                  <Plus /> New broadcast
                </Button>
              )
            }
          />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>Name</TH>
                <TH>Status</TH>
                <TH className="text-right">Recipients</TH>
                <TH className="text-right">Sent</TH>
                <TH className="text-right">Delivered</TH>
                <TH className="text-right">Read</TH>
                <TH className="text-right">Failed</TH>
                <TH className="text-right">Lead Orbit fee</TH>
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((c) => (
                <TR key={c.id} data-testid="wa-campaign-row">
                  <TD>
                    <Link className="font-medium hover:underline" to={`/apps/${appId}/whatsapp/campaigns/${c.id}`}>
                      {c.name}
                    </Link>
                    <p className="text-xs text-muted-foreground">
                      {c.template?.name ?? 'No template'} ·{' '}
                      {c.status === 'scheduled' && c.scheduled_at ? `for ${formatDateTime(c.scheduled_at)}` : c.launched_at ? `sent ${timeAgo(c.launched_at)}` : `created ${timeAgo(c.created_at)}`}
                    </p>
                  </TD>
                  <TD>
                    <CampaignStatusBadge status={c.status} />
                  </TD>
                  <TD className="text-right tabular-nums">{c.stats.recipients || c.recipient_count || '—'}</TD>
                  <TD className="text-right tabular-nums">{c.stats.sent}</TD>
                  <TD className="text-right tabular-nums">{c.stats.delivered}</TD>
                  <TD className="text-right tabular-nums">{c.stats.read}</TD>
                  <TD className={cn('text-right tabular-nums', c.stats.failed > 0 && 'text-destructive')}>{c.stats.failed}</TD>
                  <TD className="text-right tabular-nums">{c.currency ? money(c.stats.fee, c.currency) : '—'}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </Card>
    </div>
  )
}

/** /whatsapp/campaigns/new?segment_id=…|list_id=…|contact_ids=…: create a draft with that audience and open it. */
export function WhatsAppNewCampaignRoute() {
  const { app } = useWorkspace()
  const appId = app!.id
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [error, setError] = useState<unknown>(null)
  const started = useRef(false)
  const run = useCallback(async () => {
    setError(null)
    const audience = audienceFromParams(params)
    try {
      const c = await whatsappApi(appId).createCampaign({
        name: params.get('name') || `Broadcast ${new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`,
        ...(audience ? { audience } : {}),
      })
      navigate(`/apps/${appId}/whatsapp/campaigns/${c.id}`, { replace: true })
    } catch (e) {
      setError(e)
    }
  }, [appId, navigate, params])
  useEffect(() => {
    if (started.current) return
    started.current = true
    void run()
  }, [run])
  if (!app?.whatsapp_enabled) return <WhatsAppOff />
  if (error) return <ErrorState error={error} onRetry={() => void run()} />
  return <FullPageSpinner />
}

// ------------------------------------------------------------------ one campaign

export function WhatsAppCampaignPage() {
  const { campaignId } = useParams()
  const { app, org } = useWorkspace()
  const appId = app!.id
  const { enabled, status } = useGate()
  const q = useQuery({
    queryKey: wqk.campaign(appId, campaignId!),
    queryFn: () => whatsappApi(appId).campaign(campaignId!),
    enabled,
    refetchInterval: (query) => (query.state.data && ACTIVE.includes(query.state.data.status) ? 5000 : false),
  })
  if (!enabled) return <WhatsAppOff />
  if (q.isLoading || status.isLoading) return <FullPageSpinner />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const c = q.data
  const crumbs = [
    { label: org?.name ?? '' },
    { label: app!.name, to: `/apps/${appId}` },
    { label: 'Broadcasts', to: `/apps/${appId}/whatsapp/campaigns` },
    { label: c.name },
  ]
  if (c.status === 'draft') return <Editor key={c.id} campaign={c} crumbs={crumbs} connected={!!status.data?.connected} />
  return <Report campaign={c} crumbs={crumbs} />
}

type Crumbs = { label: string; to?: string }[]

function Editor({ campaign, crumbs, connected }: { campaign: WaCampaign; crumbs: Crumbs; connected: boolean }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const templates = useApprovedTemplates(appId)
  const [name, setName] = useState(campaign.name)
  const [templateId, setTemplateId] = useState(campaign.template_id ?? '')
  const [vars, setVars] = useState<WaVariables>(campaign.variables ?? {})
  const a0 = campaign.audience ?? {}
  const hasAudience = !!(a0.all || a0.list_ids?.length || a0.segment_ids?.length || a0.contact_ids?.length)
  const [audience, setAudience] = useState<WaAudience>(hasAudience ? a0 : { all: true })
  const [save, setSave] = useState<'saved' | 'saving' | 'error' | 'idle'>('idle')
  const [when, setWhen] = useState('')
  const [confirm, setConfirm] = useState<'send' | 'delete' | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const dirty = useRef(false)
  const write = can('campaigns.write')
  const launch = can('campaigns.launch')

  const t = templates.data?.find((x) => x.id === templateId)
  // A template picked earlier that is no longer approved still shows (so it isn't silently dropped).
  const stale = campaign.template && campaign.template.id === templateId && !t ? campaign.template : null
  const count = t?.variable_count ?? 0

  const persist = useCallback(async () => {
    dirty.current = false
    setSave('saving')
    try {
      const updated = await api.updateCampaign(campaign.id, { name: name.trim() || 'Untitled', template_id: templateId || null, variables: vars, audience })
      qc.setQueryData(wqk.campaign(appId, campaign.id), updated)
      qc.invalidateQueries({ queryKey: wqk.campaigns(appId) })
      setSave('saved')
      return true
    } catch (e) {
      setSave('error')
      toast.error(errorMessage(e))
      return false
    }
  }, [api, appId, audience, campaign.id, name, qc, templateId, vars])

  // Autosave shortly after each change (and once at the start when a new draft gets the default audience).
  const first = useRef(hasAudience)
  useEffect(() => {
    if (first.current) {
      first.current = false
      return
    }
    if (!write) return
    dirty.current = true
    const h = setTimeout(() => void persist(), 700)
    return () => clearTimeout(h)
  }, [name, templateId, vars, audience]) // eslint-disable-line react-hooks/exhaustive-deps

  const estimate = useQuery({
    queryKey: [...wqk.campaign(appId, campaign.id), 'estimate', JSON.stringify(audience), templateId],
    queryFn: () => api.estimate(audience, templateId || null),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    enabled: connected,
  })
  const readiness = campaign.readiness
  const varsOk = variablesComplete(count, vars)
  const f = (n: number) => formatCount(n, app!.default_country)

  const run = async (key: string, fn: () => Promise<WaCampaign | void>, ok: string) => {
    setBusy(key)
    try {
      if (dirty.current || save === 'error') {
        if (!(await persist())) return
      }
      const r = await fn()
      if (r) qc.setQueryData(wqk.campaign(appId, campaign.id), r)
      qc.invalidateQueries({ queryKey: wqk.campaigns(appId) })
      toast.success(ok)
      setConfirm(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  if (!connected)
    return (
      <div>
        <PageHeader title={campaign.name} breadcrumbs={crumbs} />
        <Card>
          <NotConnected what="broadcasts" />
        </Card>
      </div>
    )

  return (
    <div className="space-y-6">
      <PageHeader
        title={name || 'Untitled broadcast'}
        breadcrumbs={crumbs}
        description={
          <span className="flex items-center gap-2">
            <CampaignStatusBadge status={campaign.status} />
            {write && <SaveIndicator state={save} onRetry={() => void persist()} />}
          </span>
        }
        actions={
          write && (
            <Button variant="outline" className="text-destructive" onClick={() => setConfirm('delete')}>
              <Trash2 /> Delete
            </Button>
          )
        }
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <fieldset disabled={!write} className="min-w-0 space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Message</CardTitle>
              <CardDescription>Pick an approved template and say how to fill its variables for each person.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <Field label="Name (only your team sees it)" htmlFor="wc-name">
                <Input id="wc-name" value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
              </Field>
              <Field label="Template" htmlFor="wc-template">
                <Select
                  id="wc-template"
                  value={templateId}
                  onChange={(e) => {
                    setTemplateId(e.target.value)
                    setVars(defaultVariables(templates.data?.find((x) => x.id === e.target.value)?.variable_count ?? 0))
                  }}
                  data-testid="wc-template"
                >
                  <option value="">{templates.data?.length ? 'Choose an approved template…' : 'No approved templates yet'}</option>
                  {stale && (
                    <option value={stale.id} disabled>
                      {stale.name} (not approved)
                    </option>
                  )}
                  {templates.data?.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name} · {x.language_label} · {CATEGORY_LABEL[x.category] ?? x.category}
                    </option>
                  ))}
                </Select>
              </Field>
              {templates.data?.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  <Link className="font-medium text-primary hover:underline" to={`/apps/${appId}/whatsapp/templates`}>
                    Create a template
                  </Link>{' '}
                  and wait for Meta to approve it.
                </p>
              )}
              {t?.category === 'UTILITY' && <p className="text-xs text-muted-foreground">Broadcasts still go only to people who opted in to WhatsApp.</p>}
              {t && <VariableMapper count={count} value={vars} onChange={setVars} idPrefix="wc" examples={t.examples} />}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Who gets it</CardTitle>
              <CardDescription>Only people who opted in to WhatsApp and haven’t replied STOP receive it.</CardDescription>
            </CardHeader>
            <CardContent>
              <AudiencePicker audience={audience} onChange={(a) => setAudience(a)} allHint="Everyone in this application who opted in to WhatsApp messages." />
            </CardContent>
          </Card>
        </fieldset>

        <div className="space-y-6">
          <PhonePreview {...(t ? templatePreviewProps(t) : { body: '' })} values={t ? previewValues(count, vars, t.examples) : []} businessName={app?.name} />

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Estimate</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm" data-testid="wc-estimate">
              {estimate.isLoading ? (
                <LoadingRows rows={2} />
              ) : estimate.isError ? (
                <p className="text-destructive">{errorMessage(estimate.error)}</p>
              ) : estimate.data ? (
                <>
                  <p>
                    <span className="text-2xl font-semibold tabular-nums">{f(estimate.data.eligible)}</span>{' '}
                    <span className="text-muted-foreground">of {f(estimate.data.matched)} will get it</span>
                  </p>
                  {Object.entries(estimate.data.excluded).some(([, n]) => n > 0) && (
                    <ul className="space-y-0.5 text-xs text-muted-foreground">
                      {Object.entries(estimate.data.excluded)
                        .filter(([, n]) => n > 0)
                        .map(([k, n]) => (
                          <li key={k} className="flex justify-between gap-2">
                            <span>{EXCLUDED_LABEL[k] ?? k}</span>
                            <span className="tabular-nums">{f(n)}</span>
                          </li>
                        ))}
                    </ul>
                  )}
                  <div className="border-t pt-2">
                    <p className="flex justify-between">
                      <span>Lead Orbit fee</span>
                      <span className="font-medium tabular-nums">{money(estimate.data.cost.total, estimate.data.cost.currency)}</span>
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {money(estimate.data.cost.per_message, estimate.data.cost.currency)} per message, from your wallet. {estimate.data.cost.note}
                    </p>
                  </div>
                </>
              ) : null}
            </CardContent>
          </Card>

          {readiness && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Ready to send?</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-2 text-sm" data-testid="wc-readiness">
                  {readiness.checks.map((x) => (
                    <li key={x.key} className="flex gap-2">
                      {x.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success-strong" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" />}
                      <span>
                        <span className={cn(x.ok && 'text-foreground/70')}>{x.label}</span>
                        {!x.ok && x.detail && <span className="block text-xs text-muted-foreground">{x.detail}</span>}
                      </span>
                    </li>
                  ))}
                  {t && !varsOk && (
                    <li className="flex gap-2">
                      <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" />
                      <span>Fill in every variable</span>
                    </li>
                  )}
                </ul>
              </CardContent>
            </Card>
          )}

          {launch && (
            <Card>
              <CardContent className="space-y-3 pt-6">
                <Button className="w-full" onClick={() => setConfirm('send')} disabled={!readiness?.ready || !varsOk || !!busy || save === 'saving'} data-testid="wc-send">
                  <Send /> Send now
                </Button>
                <div className="space-y-2 border-t pt-3">
                  <Field label="Or schedule it" htmlFor="wc-when" hint={`Time zone: ${app!.timezone}`}>
                    <DateTimePicker id="wc-when" value={when} onChange={setWhen} min={new Date().toISOString().slice(0, 10)} />
                  </Field>
                  <Button
                    variant="outline"
                    className="w-full"
                    disabled={!when || !readiness?.ready || !varsOk || !!busy}
                    loading={busy === 'schedule'}
                    onClick={() => run('schedule', () => api.schedule(campaign.id, when, app!.timezone), 'Broadcast scheduled')}
                    data-testid="wc-schedule"
                  >
                    <CalendarClock /> Schedule
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirm === 'send'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Send this broadcast now?"
        description={`It goes to ${estimate.data ? f(estimate.data.eligible) : 'everyone eligible'} people on WhatsApp. This can’t be undone, but you can pause it while it sends.`}
        confirmLabel="Send now"
        loading={busy === 'send'}
        onConfirm={() => run('send', () => api.send(campaign.id), 'Sending started')}
      />
      <ConfirmDialog
        open={confirm === 'delete'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Delete this broadcast?"
        description="The draft is removed. This can’t be undone."
        confirmLabel="Delete"
        destructive
        loading={busy === 'delete'}
        onConfirm={async () => {
          setBusy('delete')
          try {
            await api.deleteCampaign(campaign.id)
            qc.invalidateQueries({ queryKey: wqk.campaigns(appId) })
            toast.success('Broadcast deleted')
            navigate(`/apps/${appId}/whatsapp/campaigns`)
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(null)
          }
        }}
      />
    </div>
  )
}

// ------------------------------------------------------------------ report

const RECIPIENT_FILTERS: [string, string][] = [
  ['', 'Everyone'],
  ['sent', 'Sent'],
  ['delivered', 'Delivered'],
  ['read', 'Read'],
  ['failed', 'Failed'],
  ['skipped', 'Skipped'],
  ['queued', 'Waiting'],
]
const PAGE = 100

function Report({ campaign: c, crumbs }: { campaign: WaCampaign; crumbs: Crumbs }) {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const api = whatsappApi(appId)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [filter, setFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [confirm, setConfirm] = useState<'cancel' | 'delete' | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const active = ACTIVE.includes(c.status)
  const rec = useQuery({
    queryKey: [...wqk.recipients(appId, c.id), filter, offset],
    queryFn: () => api.recipients(c.id, { status: filter || undefined, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
    refetchInterval: active ? 5000 : false,
  })
  const launch = can('campaigns.launch')
  const s = c.stats
  const cur = c.currency

  const act = async (key: string, fn: () => Promise<WaCampaign>, ok: string) => {
    setBusy(key)
    try {
      const r = await fn()
      qc.setQueryData(wqk.campaign(appId, c.id), r)
      qc.invalidateQueries({ queryKey: wqk.campaigns(appId) })
      toast.success(ok)
      setConfirm(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const pct = (n: number) => (s.sent ? `${Math.round((n / s.sent) * 100)}%` : '—')

  return (
    <div className="space-y-6">
      <PageHeader
        title={c.name}
        breadcrumbs={crumbs}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <CampaignStatusBadge status={c.status} />
            {c.template && <span>Template: {c.template.name}</span>}
            {c.status === 'scheduled' && c.scheduled_at && <span>Sends {formatDateTime(c.scheduled_at)}</span>}
            {c.launched_at && <span>Started {formatDateTime(c.launched_at)}</span>}
            {c.completed_at && <span>Finished {formatDateTime(c.completed_at)}</span>}
          </span>
        }
        actions={
          <>
            {launch && c.status === 'scheduled' && (
              <Button variant="outline" loading={busy === 'unschedule'} onClick={() => act('unschedule', () => api.action(c.id, 'unschedule'), 'Back to draft')}>
                Unschedule
              </Button>
            )}
            {launch && (c.status === 'queued' || c.status === 'sending') && (
              <Button variant="outline" loading={busy === 'pause'} onClick={() => act('pause', () => api.action(c.id, 'pause'), 'Paused')} data-testid="wc-pause">
                <Pause /> Pause
              </Button>
            )}
            {launch && c.status === 'paused' && (
              <Button loading={busy === 'resume'} onClick={() => act('resume', () => api.action(c.id, 'resume'), 'Sending again')} data-testid="wc-resume">
                <Play /> Resume
              </Button>
            )}
            {launch && active && (
              <Button variant="outline" className="text-destructive" onClick={() => setConfirm('cancel')} data-testid="wc-cancel">
                <XCircle /> Cancel
              </Button>
            )}
            {can('campaigns.write') && FINAL.includes(c.status) && (
              <Button variant="outline" className="text-destructive" onClick={() => setConfirm('delete')}>
                <Trash2 /> Delete
              </Button>
            )}
          </>
        }
      />
      {c.error && (
        <p className="flex items-start gap-2 rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-sm text-danger-strong">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {c.error}
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6" data-testid="wc-stats">
        <Stat label="Recipients" value={s.recipients || c.recipient_count} />
        <Stat label="Sent" value={s.sent} />
        <Stat label="Delivered" value={s.delivered} sub={pct(s.delivered)} />
        <Stat label="Read" value={s.read} sub={pct(s.read)} />
        <Stat label="Failed" value={s.failed} tone={s.failed ? 'bad' : undefined} />
        <Stat label="Lead Orbit fee" text={cur ? money(s.fee, cur) : '—'} sub="Meta bills you separately" />
      </div>
      {Object.values(c.excluded ?? {}).some((n) => (n ?? 0) > 0) && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Not sent to</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              {Object.entries(c.excluded)
                .filter(([, n]) => (n ?? 0) > 0)
                .map(([k, n]) => (
                  <li key={k} className="flex justify-between gap-2 text-muted-foreground">
                    <span>{EXCLUDED_LABEL[k] ?? k}</span>
                    <span className="tabular-nums">{n}</span>
                  </li>
                ))}
            </ul>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle className="text-base">Recipients</CardTitle>
          <div className="w-44">
            <Select
              aria-label="Filter recipients"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value)
                setOffset(0)
              }}
            >
              {RECIPIENT_FILTERS.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </Select>
          </div>
        </CardHeader>
        {rec.isLoading ? (
          <LoadingRows />
        ) : rec.isError ? (
          <ErrorState error={rec.error} onRetry={() => rec.refetch()} />
        ) : !rec.data?.items.length ? (
          <EmptyState title="Nobody here" description={c.status === 'scheduled' ? 'Recipients are picked when it starts sending.' : 'No recipients match this filter.'} />
        ) : (
          <>
            <Table>
              <THead>
                <TR>
                  <TH>Person</TH>
                  <TH>Status</TH>
                  <TH>Sent</TH>
                  <TH>Read</TH>
                  <TH className="text-right">Fee</TH>
                </TR>
              </THead>
              <TBody>
                {rec.data.items.map((r) => (
                  <TR key={r.id}>
                    <TD>
                      {r.contact_id ? (
                        <Link className="font-medium hover:underline" to={`/apps/${appId}/audience/contacts/${r.contact_id}`}>
                          {r.name}
                        </Link>
                      ) : (
                        <span className="font-medium">{r.name}</span>
                      )}
                      {r.phone && <p className="text-xs text-muted-foreground">{r.phone}</p>}
                    </TD>
                    <TD>
                      <span className="inline-flex items-center gap-1.5 text-sm">
                        <StatusTicks status={r.status} error={r.error} /> {MESSAGE_STATUS_LABEL[r.status] ?? r.status}
                      </span>
                      {r.error && <p className="max-w-xs text-xs text-destructive">{r.error}</p>}
                    </TD>
                    <TD className="text-xs text-muted-foreground">{r.sent_at ? formatDateTime(r.sent_at) : '—'}</TD>
                    <TD className="text-xs text-muted-foreground">{r.read_at ? formatDateTime(r.read_at) : '—'}</TD>
                    <TD className="text-right tabular-nums">{cur ? money(r.fee, cur) : r.fee}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
            {rec.data.total > PAGE && (
              <div className="flex items-center justify-between border-t px-4 py-3 text-sm text-muted-foreground">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE, rec.data.total)} of {rec.data.total}
                </span>
                <div className="flex gap-2">
                  <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                    Previous
                  </Button>
                  <Button variant="outline" size="sm" disabled={offset + PAGE >= rec.data.total} onClick={() => setOffset(offset + PAGE)}>
                    Next
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </Card>
      <ConfirmDialog
        open={confirm === 'cancel'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Cancel this broadcast?"
        description="Messages not sent yet are skipped and not charged. Messages already sent stay sent."
        confirmLabel="Cancel broadcast"
        destructive
        loading={busy === 'cancel'}
        onConfirm={() => act('cancel', () => api.action(c.id, 'cancel'), 'Broadcast cancelled')}
      />
      <ConfirmDialog
        open={confirm === 'delete'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Delete this broadcast?"
        description="Its report is removed. Messages already sent stay in each person’s WhatsApp conversation."
        confirmLabel="Delete"
        destructive
        loading={busy === 'delete'}
        onConfirm={async () => {
          setBusy('delete')
          try {
            await api.deleteCampaign(c.id)
            qc.invalidateQueries({ queryKey: wqk.campaigns(appId) })
            toast.success('Broadcast deleted')
            navigate(`/apps/${appId}/whatsapp/campaigns`)
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(null)
          }
        }}
      />
    </div>
  )
}

function Stat({ label, value, text, sub, tone }: { label: string; value?: number; text?: string; sub?: string; tone?: 'bad' }) {
  return (
    <Card className="p-4">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={cn('mt-1 text-2xl font-semibold tabular-nums', tone === 'bad' && 'text-destructive')}>{text ?? (value ?? 0).toLocaleString()}</p>
      {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
    </Card>
  )
}
