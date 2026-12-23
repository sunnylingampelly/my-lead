/** One lead source: how to connect it (URL, Google key, steps), recent leads, field mapping and what a lead does. */
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ChevronDown, Clock3, Download, History, KeyRound, MoreHorizontal, Plus, RefreshCw, Send, Trash2, Webhook, X } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { leadSourcesApi, lsk, useLeadDeliveries, useLeadSource, useLeadSourcesMeta } from '@/api/leadSources'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatCount } from '@/lib/regions'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'
import { CheckList, CopyButton, Section, Switch } from '@/modules/forms/ui'
import type { LeadDelivery, LeadSource, LeadSourcePull, LeadSourcesMeta, LeadSourceUpdate } from '@/types/leadSources'
import { FacebookConnect } from './FacebookConnect'
import { SourceStatus } from './LeadSourcesPage'
import { KIND_META, normKey, payloadKeys, TARGET_LABEL } from './meta'
import { productName } from '@/lib/brand'

export function LeadSourceDetailPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const { sourceId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useLeadSource(appId, sourceId)
  const meta = useLeadSourcesMeta(appId)
  const write = can('lead_sources.write')
  const [confirm, setConfirm] = useState<'delete' | 'rotate' | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const base = `/apps/${appId}/lead-sources`
  const api = leadSourcesApi(appId)

  const refresh = () => qc.invalidateQueries({ queryKey: lsk.all(appId) })
  const save = async (body: LeadSourceUpdate, done = 'Saved') => {
    try {
      const s = await api.update(sourceId, body)
      qc.setQueryData(lsk.source(appId, sourceId), s)
      await refresh()
      toast.success(done)
      return true
    } catch (e) {
      toast.error(errorMessage(e))
      return false
    }
  }
  const sendTest = async () => {
    setBusy('test')
    try {
      const { delivery } = await api.sendTest(sourceId)
      await refresh()
      if (delivery.status === 'ok') toast.success(`Test lead received: ${delivery.contact_name ?? 'contact'} ${delivery.outcome === 'created' ? 'created' : 'updated'}`)
      else toast.error(delivery.message ?? 'The test lead was not accepted')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  if (q.isLoading) return <LoadingRows rows={6} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const s = q.data
  const kind = KIND_META[s.kind]
  const Icon = kind?.icon ?? Webhook

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Lead sources', to: base }, { label: s.name }]}
        title={s.name}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            <Icon className="size-3.5 text-primary" /> {kind?.name}
            <SourceStatus source={s} />
            <span>
              · {formatCount(s.received_count, app!.default_country)} leads{s.last_received_at ? `, last ${timeAgo(s.last_received_at)}` : ''}
            </span>
          </span>
        }
        actions={
          write && (
            <>
              <Button variant="outline" onClick={sendTest} loading={busy === 'test'} data-testid="send-test-lead">
                <Send /> Send test lead
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label="More actions">
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {s.kind !== 'facebook' && (
                    <>
                      <DropdownMenuItem onSelect={() => setConfirm('rotate')}>
                        <RefreshCw /> Change webhook URL
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                    </>
                  )}
                  <DropdownMenuItem destructive onSelect={() => setConfirm('delete')}>
                    <Trash2 /> Delete source
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </>
          )
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-6">
          <Section title="Connect" description={s.kind === 'facebook' ? 'Leads from your Facebook and Instagram lead ads become contacts in this application.' : 'Leads posted to this URL become contacts in this application.'}>
            {write && (
              <Switch
                id="ls-enabled"
                checked={s.enabled}
                onChange={(v) => void save({ enabled: v }, v ? 'Lead source turned on' : 'Lead source turned off')}
                label="Receive leads"
                hint={s.kind === 'facebook' ? (s.enabled ? 'New leads from the connected Page are added.' : 'Turned off: leads from the Page are not added as contacts.') : s.enabled ? 'Leads sent to the URL are accepted.' : 'Turned off: leads sent to the URL are refused and not stored as contacts.'}
              />
            )}
            {s.kind === 'facebook' && !app?.lead_ads_enabled ? (
              <div className="flex items-start gap-3 rounded-lg border bg-muted/40 px-4 py-3 text-sm" data-testid="lead-ads-coming-soon">
                <Clock3 className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <div>
                  <p className="font-medium">Facebook & Instagram lead ads are coming soon</p>
                  <p className="text-muted-foreground">You can’t connect a Page or receive leads from lead ads yet. Use another lead source for now; we’ll let you know when this is ready.</p>
                </div>
              </div>
            ) : s.kind === 'facebook' && s.facebook ? (
              <FacebookConnect appId={appId} source={s} write={write} />
            ) : s.url ? (
              <>
                <Field label="Webhook URL" htmlFor="ls-url" hint="Keep it private: anyone with this URL can add leads. Change it from the menu if it leaks.">
                  <div className="flex gap-2">
                    <Input id="ls-url" readOnly value={s.url} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} data-testid="webhook-url" />
                    <CopyButton text={s.url} label="Copy URL" testId="copy-webhook-url" />
                  </div>
                </Field>
                {s.kind === 'google_ads' && s.verify_key && (
                  <Field label="Key" htmlFor="ls-key" hint="Paste this into the Key field of the lead form’s webhook settings. Leads with another key are refused.">
                    <div className="flex gap-2">
                      <Input id="ls-key" readOnly value={s.verify_key} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
                      <CopyButton text={s.verify_key} label="Copy key" testId="copy-google-key" />
                    </div>
                  </Field>
                )}
              </>
            ) : (
              <p className="text-sm text-muted-foreground">Only people who can manage lead sources see the webhook URL.</p>
            )}
            <ol className="list-decimal space-y-1.5 pl-5 text-sm text-muted-foreground">
              {kind?.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          </Section>

          {s.kind === 'indiamart' && s.pull && <IndiaMartPull appId={appId} source={s} pull={s.pull} write={write} />}

          {/* Keyed on updated_at: the editors start again from what was saved. */}
          <MappingEditor key={`map-${s.updated_at}`} source={s} meta={meta.data} write={write} onSave={(m) => save({ field_mapping: m }, 'Field mapping saved')} />

          <ActionsSection key={`act-${s.updated_at}`} source={s} meta={meta.data} write={write} onSave={save} />
        </div>

        <div className="min-w-0">
          <Deliveries appId={appId} source={s} />
        </div>
      </div>

      <ConfirmDialog
        open={confirm === 'delete'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={`Delete “${s.name}”?`}
        description="The webhook URL stops working at once and the delivery log is removed. Contacts it created stay in your audience."
        confirmLabel="Delete source"
        destructive
        loading={busy === 'delete'}
        onConfirm={async () => {
          setBusy('delete')
          try {
            await api.remove(s.id)
            await refresh()
            toast.success('Lead source deleted')
            navigate(base)
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(null)
            setConfirm(null)
          }
        }}
      />
      <ConfirmDialog
        open={confirm === 'rotate'}
        onOpenChange={(o) => !o && setConfirm(null)}
        title="Change the webhook URL?"
        description="The current URL stops working at once. Give the new URL to everyone who sends leads to this source."
        confirmLabel="Change URL"
        loading={busy === 'rotate'}
        onConfirm={async () => {
          setBusy('rotate')
          try {
            const n = await api.rotateUrl(s.id)
            qc.setQueryData(lsk.source(appId, s.id), n)
            await refresh()
            toast.success('New webhook URL ready')
          } catch (e) {
            toast.error(errorMessage(e))
          } finally {
            setBusy(null)
            setConfirm(null)
          }
        }}
      />
    </>
  )
}

// ------------------------------------------------------------------ IndiaMART pull (CRM key)

const PULL_BADGE: Record<NonNullable<LeadSourcePull['status']>, { label: string; variant: 'success' | 'destructive' | 'warning' }> = {
  ok: { label: 'Working', variant: 'success' },
  error: { label: 'Error', variant: 'destructive' },
  rate_limited: { label: 'Rate limited', variant: 'warning' },
  paused: { label: 'Paused', variant: 'warning' },
}

function IndiaMartPull({ appId, source, pull, write }: { appId: string; source: LeadSource; pull: LeadSourcePull; write: boolean }) {
  const qc = useQueryClient()
  const api = leadSourcesApi(appId)
  const [key, setKey] = useState('')
  const [editing, setEditing] = useState(!pull.has_key)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirmRemove, setConfirmRemove] = useState(false)
  const badge = pull.status ? PULL_BADGE[pull.status] : null

  const apply = async (s: LeadSource) => {
    qc.setQueryData(lsk.source(appId, source.id), s)
    await qc.invalidateQueries({ queryKey: lsk.all(appId) })
  }
  const saveSettings = async (body: Parameters<typeof api.savePull>[1], done: string, what: string) => {
    setBusy(what)
    try {
      const s = await api.savePull(source.id, body)
      await apply(s)
      toast.success(done)
      if (body.key) {
        setKey('')
        setEditing(false)
      }
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const run = async (backfill: boolean) => {
    setBusy(backfill ? 'backfill' : 'pull')
    try {
      const r = await api.pullNow(source.id, backfill)
      await apply(r.source)
      if (r.status === 'ok') toast.success(r.duplicates ? `${r.message} (${r.duplicates} already received)` : r.message)
      else toast.error(r.message)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Section
      title="Pull from IndiaMART"
      description={`Can’t set up IndiaMART’s push? Save your Lead Manager CRM key and ${productName()} fetches new IndiaMART leads for you. Leads that also arrive through the webhook URL are added only once.`}
    >
      <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="indiamart-pull-status">
        {badge ? <Badge variant={badge.variant}>{badge.label}</Badge> : <Badge variant="outline">{pull.has_key ? (pull.enabled ? 'Waiting for the first pull' : 'Not pulling') : 'No key saved'}</Badge>}
        {pull.last_pulled_at && (
          <span className="text-muted-foreground" title={formatDateTime(pull.last_pulled_at)}>
            Last pulled {timeAgo(pull.last_pulled_at)}
          </span>
        )}
        {pull.pulled_until && <span className="text-muted-foreground">· leads up to {formatDateTime(pull.pulled_until)}</span>}
      </div>
      {pull.error && (
        <p role="alert" className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-sm text-danger-strong">
          {pull.error}
        </p>
      )}

      {write ? (
        <>
          <Field label="CRM key" htmlFor="im-key" hint={pull.has_key && !editing ? 'Saved and encrypted. It is never shown again.' : 'Paste the key from IndiaMART Lead Manager. It is stored encrypted.'}>
            {pull.has_key && !editing ? (
              <div className="flex flex-wrap gap-2">
                <Input id="im-key" readOnly value={pull.key_hint ?? '••••'} className="max-w-48 font-mono text-xs" />
                <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                  <KeyRound /> Change key
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirmRemove(true)}>
                  Remove
                </Button>
              </div>
            ) : (
              <form
                className="flex flex-wrap gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  if (key.trim()) void saveSettings({ key: key.trim(), ...(pull.has_key ? {} : { enabled: true }) }, 'CRM key saved', 'key')
                }}
              >
                <Input id="im-key" type="password" autoComplete="off" spellCheck={false} placeholder="Your IndiaMART CRM key" value={key} maxLength={200} onChange={(e) => setKey(e.target.value)} className="min-w-0 flex-1 font-mono text-xs" data-testid="indiamart-key" />
                <Button type="submit" size="sm" loading={busy === 'key'} disabled={!key.trim()}>
                  Save key
                </Button>
                {pull.has_key && (
                  <Button type="button" variant="ghost" size="sm" onClick={() => (setEditing(false), setKey(''))}>
                    Cancel
                  </Button>
                )}
              </form>
            )}
          </Field>
          <Switch
            id="im-pull-enabled"
            checked={pull.enabled}
            disabled={!pull.has_key || busy === 'toggle'}
            onChange={(v) => void saveSettings({ enabled: v }, v ? 'Automatic pulling turned on' : 'Automatic pulling turned off', 'toggle')}
            label="Pull leads automatically"
            hint={
              !pull.has_key
                ? 'Save a CRM key first.'
                : pull.enabled
                  ? `Checked every ${pull.interval_minutes} minutes${pull.next_pull_at ? `, next ${formatDateTime(pull.next_pull_at)}` : ''}.`
                  : pull.status === 'paused'
                    ? 'Paused because IndiaMART refused the key. Save a new key, or turn this on to try again.'
                    : 'Off: IndiaMART leads are fetched only when you click Pull now.'
            }
          />
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => void run(false)} loading={busy === 'pull'} disabled={!pull.has_key || !source.enabled || busy !== null} data-testid="indiamart-pull-now">
              <Download /> Pull now
            </Button>
            <Button variant="ghost" size="sm" onClick={() => void run(true)} loading={busy === 'backfill'} disabled={!pull.has_key || !source.enabled || busy !== null} data-testid="indiamart-backfill">
              <History /> Fetch the last 7 days
            </Button>
          </div>
          {!source.enabled && <p className="text-xs text-muted-foreground">This lead source is turned off, so nothing is pulled.</p>}
          <p className="text-xs text-muted-foreground">IndiaMART allows one pull every 5 minutes.</p>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">Only people who can manage lead sources can change the CRM key.</p>
      )}

      <div>
        <p className="mb-1 text-sm font-medium">Where to find the CRM key</p>
        <ol className="list-decimal space-y-1.5 pl-5 text-sm text-muted-foreground">
          <li>Sign in to the IndiaMART Seller Panel (seller.indiamart.com) and open Lead Manager.</li>
          <li>Open the CRM integration (Pull API) page at seller.indiamart.com/leadmanager/crmapi and generate a key (API version 2).</li>
          <li>Copy the key and save it above. Generating a new key in IndiaMART stops the old one, and IndiaMART expires a key that isn’t used for 7 days: keep automatic pulling on, or save the new key here.</li>
        </ol>
      </div>

      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={(o) => !o && setConfirmRemove(false)}
        title="Remove the CRM key?"
        description={`${productName()} stops pulling leads from IndiaMART. Leads already received stay in your audience, and the webhook URL keeps working.`}
        confirmLabel="Remove key"
        destructive
        loading={busy === 'remove'}
        onConfirm={async () => {
          await saveSettings({ clear_key: true }, 'CRM key removed', 'remove')
          setConfirmRemove(false)
          setEditing(true)
        }}
      />
    </Section>
  )
}

// ------------------------------------------------------------------ field mapping

type Row = { key: string; target: string }

function MappingEditor({ source, meta, write, onSave }: { source: LeadSource; meta?: LeadSourcesMeta; write: boolean; onSave: (m: Record<string, string>) => Promise<boolean> }) {
  const { app } = useWorkspace()
  const deliveries = useLeadDeliveries(app!.id, source.id)
  const initial = useMemo(() => Object.entries(source.field_mapping).map(([key, target]) => ({ key, target })), [source.field_mapping])
  const [rows, setRows] = useState<Row[]>(initial)
  const [saving, setSaving] = useState(false)

  const targets: { value: string; label: string }[] = [
    ...Object.entries(TARGET_LABEL).map(([value, label]) => ({ value, label })),
    ...(meta?.custom_fields ?? []).map((f) => ({ value: `attr:${f.key}`, label: `Custom field: ${f.label}` })),
  ]
  const mapped = new Set(rows.map((r) => normKey(r.key)))
  const seen = Array.from(new Set((deliveries.data ?? []).slice(0, 10).flatMap((d) => payloadKeys(d.payload)))).filter((k) => !mapped.has(k)).slice(0, 30)
  const dirty = JSON.stringify(rows.filter((r) => r.key.trim())) !== JSON.stringify(initial)
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  const save = async () => {
    const m: Record<string, string> = {}
    for (const r of rows) if (r.key.trim()) m[normKey(r.key)] = r.target
    setSaving(true)
    await onSave(m)
    setSaving(false)
  }

  return (
    <Section
      title="Field mapping"
      description="Common names such as name, mobile, email, city, company and message are matched automatically. Map anything else here; unmapped fields go to a matching custom field or to a note on the contact."
    >
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No custom mapping. Automatic matching is used for every field.</p>
      ) : (
        <div className="space-y-2" data-testid="mapping-rows">
          {rows.map((r, i) => (
            <div key={i} className="flex items-center gap-2">
              <Input aria-label="Incoming field" placeholder="Incoming field, e.g. cust_mobile" value={r.key} maxLength={80} disabled={!write} onChange={(e) => set(i, { key: e.target.value })} className="font-mono text-xs" />
              <span className="shrink-0 text-muted-foreground" aria-hidden>
                →
              </span>
              <Select aria-label="Goes to" value={r.target} disabled={!write} onChange={(e) => set(i, { target: e.target.value })}>
                {targets.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </Select>
              {write && (
                <Button variant="ghost" size="icon" aria-label="Remove mapping" onClick={() => setRows(rows.filter((_, j) => j !== i))}>
                  <X />
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
      {write && seen.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs text-muted-foreground">Fields seen in recent leads:</p>
          <div className="flex flex-wrap gap-1.5">
            {seen.map((k) => (
              <button key={k} type="button" className="rounded-full border px-2 py-0.5 font-mono text-[11px] hover:border-primary/50 hover:bg-accent" onClick={() => setRows([...rows, { key: k, target: 'note' }])}>
                + {k}
              </button>
            ))}
          </div>
        </div>
      )}
      {write && (
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => setRows([...rows, { key: '', target: 'note' }])} data-testid="add-mapping">
            <Plus /> Add mapping
          </Button>
          <Button size="sm" onClick={save} loading={saving} disabled={!dirty} data-testid="save-mapping">
            Save mapping
          </Button>
        </div>
      )}
    </Section>
  )
}

// ------------------------------------------------------------------ what a lead does

function ActionsSection({ source, meta, write, onSave }: { source: LeadSource; meta?: LeadSourcesMeta; write: boolean; onSave: (b: LeadSourceUpdate) => Promise<boolean> }) {
  const [name, setName] = useState(source.name)
  const [tags, setTags] = useState(source.tag_ids)
  const [owner, setOwner] = useState(source.owner_id ?? '')
  const [notifyIds, setNotifyIds] = useState(source.notify_user_ids)
  const [saving, setSaving] = useState(false)
  const dirty =
    name.trim() !== source.name ||
    JSON.stringify(tags) !== JSON.stringify(source.tag_ids) ||
    owner !== (source.owner_id ?? '') ||
    JSON.stringify(notifyIds) !== JSON.stringify(source.notify_user_ids)
  const person = (u: { full_name: string | null; email: string }) => u.full_name || u.email

  const save = async () => {
    if (!name.trim()) return
    setSaving(true)
    await onSave({ name: name.trim(), tag_ids: tags, notify_user_ids: notifyIds, ...(owner ? { owner_id: owner } : { clear_owner: true }) })
    setSaving(false)
  }

  return (
    <Section title="When a lead arrives" description="Every lead creates or updates a contact (matched on email or phone), becomes a CRM lead and starts automations that use “Lead arrives from a lead source”.">
      <Field label="Name" htmlFor="ls-edit-name" hint="Saved as the source of contacts this creates.">
        <Input id="ls-edit-name" value={name} maxLength={120} disabled={!write} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Owner" htmlFor="ls-owner" hint="New leads without an owner go to this person. Leave empty to use your CRM assignment rules.">
        <Select id="ls-owner" value={owner} disabled={!write} onChange={(e) => setOwner(e.target.value)}>
          <option value="">Assignment rules decide</option>
          {(meta?.owners ?? []).map((u) => (
            <option key={u.id} value={u.id}>
              {person(u)}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Add tags" htmlFor="ls-tags">
        <CheckList idPrefix="ls-tag" items={(meta?.tags ?? []).map((t) => ({ id: t.id, label: t.name }))} value={tags} onChange={setTags} disabled={!write} empty="No tags yet. Create tags under Audience → Tags." />
      </Field>
      <Field label={`Notify in ${productName()}`} htmlFor="ls-notify" hint="Each person gets an in-app notification for every lead. The owner is always told.">
        <CheckList idPrefix="ls-notify" items={(meta?.team ?? []).map((u) => ({ id: u.id, label: person(u) }))} value={notifyIds} onChange={setNotifyIds} disabled={!write} empty="No one else has access to this application." />
      </Field>
      {write && (
        <Button size="sm" onClick={save} loading={saving} disabled={!dirty || !name.trim()} data-testid="save-lead-actions">
          Save
        </Button>
      )}
    </Section>
  )
}

// ------------------------------------------------------------------ delivery log

const STATUS_BADGE: Record<LeadDelivery['status'], { label: string; variant: 'success' | 'destructive' | 'warning' }> = {
  ok: { label: 'Received', variant: 'success' },
  error: { label: 'Error', variant: 'destructive' },
  rejected: { label: 'Refused', variant: 'warning' },
}

function Deliveries({ appId, source }: { appId: string; source: LeadSource }) {
  const q = useLeadDeliveries(appId, source.id)
  const [open, setOpen] = useState<string | null>(null)
  return (
    <Section title="Recent leads" description="The last 50 deliveries to this source, newest first. Refreshes every few seconds.">
      {q.isLoading ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.length ? (
        <EmptyState icon={Webhook} title="Nothing received yet" description="Send a test lead, or connect the URL. Each delivery shows here with what was received." className="py-8" />
      ) : (
        <ul className="-mx-2 divide-y" data-testid="deliveries">
          {q.data.map((d) => {
            const b = STATUS_BADGE[d.status]
            const expanded = open === d.id
            return (
              <li key={d.id} className="px-2 py-2.5">
                <button type="button" className="flex w-full items-start gap-3 text-left" onClick={() => setOpen(expanded ? null : d.id)} aria-expanded={expanded}>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-1.5">
                      <Badge variant={b.variant}>{b.label}</Badge>
                      {d.is_test && <Badge variant="outline">Test</Badge>}
                      {d.outcome === 'duplicate' && <Badge variant="outline">Duplicate</Badge>}
                      <span className="truncate text-sm font-medium">{d.contact_name ?? d.message ?? '—'}</span>
                    </span>
                    <span className="mt-0.5 block text-xs text-muted-foreground" title={formatDateTime(d.created_at)}>
                      {timeAgo(d.created_at)}
                      {d.contact_name && d.message ? ` · ${d.message}` : ''}
                    </span>
                  </span>
                  <ChevronDown className={cn('mt-1 size-4 shrink-0 text-muted-foreground transition-transform', expanded && 'rotate-180')} />
                </button>
                {expanded && (
                  <div className="mt-2 space-y-2">
                    {d.contact_id && (
                      <Link to={`/apps/${appId}/audience/contacts/${d.contact_id}`} className="text-xs font-medium text-primary hover:underline">
                        Open contact
                      </Link>
                    )}
                    <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md border bg-muted/50 p-3 font-mono text-xs leading-relaxed">{JSON.stringify(d.payload, null, 2)}</pre>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </Section>
  )
}
