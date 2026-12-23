/** Application settings → Privacy: the DPDP privacy notice, the Manage my data page, privacy requests (with due
 * dates, actions and an audit trail), the optional retention policy, the readiness checklist and the DPA template. */
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CheckCircle2, Circle, CircleHelp, Download, ExternalLink, ShieldCheck } from 'lucide-react'
import { dpaTemplateUrl, dpdpApi, type PrivacyRequestItem, type PrivacySettingsInput, type RequestStatus } from '@/api/dpdp'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { useWorkspace } from '@/hooks/useWorkspace'
import { BreachRegisterCard } from './BreachRegister'
import { downloadFile } from '@/lib/download'
import { formatDate, formatDateTime } from '@/lib/utils'
import { productName } from '@/lib/brand'

const STATUS: Record<RequestStatus, { label: string; variant: 'default' | 'secondary' | 'success' | 'warning' }> = {
  open: { label: 'Open', variant: 'warning' },
  in_progress: { label: 'In progress', variant: 'default' },
  completed: { label: 'Completed', variant: 'success' },
  rejected: { label: 'Declined', variant: 'secondary' },
}

const TRAIL: Record<string, string> = {
  reminder_14d: 'Reminder: due in 14 days',
  reminder_3d: 'Reminder: due in 3 days',
  overdue: 'Reminder: overdue',
}

export function PrivacyTab() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const manage = can('privacy.manage')
  return (
    <div className="grid max-w-5xl gap-6 lg:grid-cols-[1fr_340px]">
      <div className="space-y-6">
        <NoticeCard appId={appId} editable={manage} />
        {manage && <RequestsCard appId={appId} />}
        {manage && <BreachRegisterCard appId={appId} />}
        {manage && <RetentionCard appId={appId} />}
      </div>
      {manage && (
        <div className="space-y-6">
          <ReadinessCard appId={appId} />
          <Card>
            <CardHeader>
              <CardTitle>Data processing agreement</CardTitle>
              <CardDescription>
                You are the Data Fiduciary; {productName()} processes personal data for you. Download a DPA template with
                your organization's name filled in. It's a template, not legal advice: have your lawyer review it.
              </CardDescription>
            </CardHeader>
            <CardFooter>
              <Button variant="outline" size="sm" data-testid="dpa-download"
                onClick={() => downloadFile(dpaTemplateUrl(org!.id), 'lead-orbit-dpa-template.md').catch((e) => toast.error(errorMessage(e)))}>
                <Download /> Download DPA template
              </Button>
            </CardFooter>
          </Card>
        </div>
      )}
    </div>
  )
}

function NoticeCard({ appId, editable }: { appId: string; editable: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['privacy-settings', appId], queryFn: () => dpdpApi(appId).settings() })
  const [form, setForm] = useState<PrivacySettingsInput>({})
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (q.data) setForm({ notice_url: q.data.notice_url ?? '', notice_text: q.data.notice_text ?? '', notice_version: q.data.notice_version,
      contact_name: q.data.contact_name ?? '', contact_email: q.data.contact_email ?? '', request_due_days: q.data.request_due_days })
  }, [q.data])
  if (q.isLoading) return <Card><LoadingRows /></Card>
  if (q.isError) return <Card><ErrorState error={q.error} onRetry={() => q.refetch()} /></Card>
  const s = q.data!
  const save = async () => {
    setSaving(true)
    try {
      await dpdpApi(appId).updateSettings(form)
      await qc.invalidateQueries({ queryKey: ['privacy-settings', appId] })
      await qc.invalidateQueries({ queryKey: ['privacy-readiness', appId] })
      toast.success('Privacy settings saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }
  const set = (k: keyof PrivacySettingsInput) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [k]: k === 'request_due_days' ? Number(e.target.value) : e.target.value })
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><ShieldCheck className="size-4 text-primary" /> Privacy notice</CardTitle>
        <CardDescription>
          Shown on your forms, booking pages and chat lead capture, and recorded with every consent. Changing the notice
          gives it a new version, so each consent record shows which wording applied.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <fieldset disabled={!editable} className="grid gap-4 sm:grid-cols-2">
          <Field label="Full privacy notice (link)" htmlFor="pn-url" className="sm:col-span-2">
            <Input id="pn-url" type="url" placeholder="https://example.com/privacy" value={form.notice_url ?? ''} onChange={set('notice_url')} />
          </Field>
          <Field label="Short notice" htmlFor="pn-text" className="sm:col-span-2"
            hint="One or two sentences: what you collect, why, and that people can withdraw consent at any time.">
            <Textarea id="pn-text" rows={3} maxLength={2000} value={form.notice_text ?? ''} onChange={set('notice_text')} />
          </Field>
          <Field label="Notice version" htmlFor="pn-ver">
            <Input id="pn-ver" maxLength={40} value={form.notice_version ?? ''} onChange={set('notice_version')} />
          </Field>
          <Field label="Days to answer requests" htmlFor="pn-due" hint={`At most ${s.max_due_days} (DPDP Rules 2025, rule 14(3), for grievances).`}>
            <Input id="pn-due" type="number" min={1} max={s.max_due_days} value={form.request_due_days ?? s.max_due_days} onChange={set('request_due_days')} />
          </Field>
          <Field label="Privacy contact name" htmlFor="pn-cn" hint="A Data Protection Officer or someone who can answer questions (rule 9).">
            <Input id="pn-cn" maxLength={120} value={form.contact_name ?? ''} onChange={set('contact_name')} />
          </Field>
          <Field label="Privacy contact email" htmlFor="pn-ce">
            <Input id="pn-ce" type="email" maxLength={320} value={form.contact_email ?? ''} onChange={set('contact_email')} />
          </Field>
        </fieldset>
        <div className="mt-4 rounded-md border bg-muted/40 p-3 text-sm">
          <p className="font-medium">Manage my data page</p>
          <p className="text-muted-foreground">
            Link to it from your privacy notice and website. People verify their email and can see and download their
            data, withdraw consent, and ask for correction or erasure or raise a grievance.
          </p>
          <a href={s.manage_url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 break-all text-primary underline" data-testid="manage-url">
            {s.manage_url} <ExternalLink className="size-3.5" />
          </a>
        </div>
      </CardContent>
      {editable && (
        <CardFooter>
          <Button onClick={save} disabled={saving} data-testid="privacy-save">Save</Button>
        </CardFooter>
      )}
    </Card>
  )
}

function ReadinessCard({ appId }: { appId: string }) {
  const q = useQuery({ queryKey: ['privacy-readiness', appId], queryFn: () => dpdpApi(appId).readiness() })
  return (
    <Card>
      <CardHeader>
        <CardTitle>DPDP readiness</CardTitle>
        <CardDescription>A starting checklist for India's DPDP Act and Rules. Not legal advice.</CardDescription>
      </CardHeader>
      <CardContent>
        {q.isLoading ? <LoadingRows rows={4} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
          <ul className="space-y-3" data-testid="dpdp-readiness">
            {q.data!.items.map((i) => (
              <li key={i.key} className="flex gap-2 text-sm">
                {i.done === true ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success-strong" />
                  : i.done === false ? <Circle className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                  : <CircleHelp className="mt-0.5 size-4 shrink-0 text-muted-foreground" />}
                <div>
                  <p className="font-medium">{i.label}</p>
                  <p className="text-muted-foreground">{i.detail}</p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function RetentionCard({ appId }: { appId: string }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['privacy-settings', appId], queryFn: () => dpdpApi(appId).settings() })
  const [months, setMonths] = useState(24)
  useEffect(() => { if (q.data) setMonths(q.data.retention_months) }, [q.data])
  if (!q.data) return null
  const s = q.data
  const update = async (body: PrivacySettingsInput) => {
    try {
      await dpdpApi(appId).updateSettings(body)
      await qc.invalidateQueries({ queryKey: ['privacy-settings', appId] })
      await qc.invalidateQueries({ queryKey: ['privacy-readiness', appId] })
      toast.success('Retention policy saved')
    } catch (e) {
      toast.error(errorMessage(e))
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">Retention of inactive leads {s.retention_enabled ? <Badge variant="success">On</Badge> : <Badge variant="secondary">Off</Badge>}</CardTitle>
        <CardDescription>
          Optional. Erase contacts with no activity and no open deal for the chosen period. Each person is emailed
          {` ${s.retention_notice_hours} `}hours beforehand and kept if they get in touch. Their consent history is kept
          without identifying them.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap items-end gap-3">
        <Field label="Inactive for (months)" htmlFor="ret-months" className="w-44">
          <Input id="ret-months" type="number" min={1} max={120} value={months} onChange={(e) => setMonths(Number(e.target.value))} />
        </Field>
        <Button variant={s.retention_enabled ? 'outline' : 'default'} data-testid="retention-toggle"
          onClick={() => update({ retention_enabled: !s.retention_enabled, retention_months: months })}>
          {s.retention_enabled ? 'Turn off' : 'Turn on'}
        </Button>
        {s.retention_enabled && months !== s.retention_months && (
          <Button variant="outline" onClick={() => update({ retention_months: months })}>Save period</Button>
        )}
      </CardContent>
    </Card>
  )
}

function RequestsCard({ appId }: { appId: string }) {
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState<RequestStatus | ''>('open')
  const [page, setPage] = useState(1)
  const q = useQuery({ queryKey: ['privacy-requests', appId, filter, page], queryFn: () => dpdpApi(appId).requests({ status: filter || undefined, page, page_size: 10 }) })
  const openId = params.get('request')
  const setOpen = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('request', id)
    else next.delete('request')
    setParams(next, { replace: true })
  }
  const pages = q.data ? Math.max(1, Math.ceil(q.data.total / q.data.page_size)) : 1
  return (
    <Card id="privacy-requests">
      <CardHeader>
        <CardTitle>Privacy requests</CardTitle>
        <CardDescription>
          Requests from your Manage my data page: access, correction, erasure, nomination, consent withdrawals and
          grievances. Each has a due date; owners and admins are alerted when one arrives.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Select aria-label="Filter requests" className="w-48" value={filter} onChange={(e) => { setFilter(e.target.value as RequestStatus | ''); setPage(1) }}>
          <option value="open">Open</option>
          <option value="completed">Completed</option>
          <option value="rejected">Declined</option>
          <option value="">All</option>
        </Select>
        {q.isLoading ? <LoadingRows rows={3} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> :
          q.data!.items.length === 0 ? <p className="text-sm text-muted-foreground">No requests here.</p> : (
            <ul className="divide-y" data-testid="privacy-requests">
              {q.data!.items.map((r) => (
                <li key={r.id}>
                  <button type="button" className="flex w-full flex-wrap items-center gap-2 py-3 text-left text-sm hover:bg-muted/40" onClick={() => setOpen(r.id)}>
                    <Badge variant={STATUS[r.status].variant}>{STATUS[r.status].label}</Badge>
                    <span className="font-medium">{r.kind_label}</span>
                    <span className="text-muted-foreground">{r.subject_label ?? 'Erased person'}</span>
                    <span className={`ml-auto text-xs ${r.overdue ? 'font-semibold text-danger-strong' : 'text-muted-foreground'}`}>
                      {r.resolved_at
                        ? `Closed ${formatDate(r.resolved_at)}`
                        : `${r.overdue ? 'Overdue since' : 'Due'} ${formatDate(r.due_at)}${r.days_left != null ? ` · ${r.days_left} day${r.days_left === 1 ? '' : 's'} left` : ''}`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        {pages > 1 && (
          <div className="flex items-center justify-end gap-2 text-sm">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <span className="text-muted-foreground">{page} / {pages}</span>
            <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </CardContent>
      {openId && <RequestDialog appId={appId} id={openId} onClose={() => setOpen(null)} />}
    </Card>
  )
}

function RequestDialog({ appId, id, onClose }: { appId: string; id: string; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['privacy-request', appId, id], queryFn: () => dpdpApi(appId).request(id) })
  const [note, setNote] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<PrivacyRequestItem>, ok: string) => {
    setBusy(true)
    try {
      qc.setQueryData(['privacy-request', appId, id], await fn())
      await qc.invalidateQueries({ queryKey: ['privacy-requests', appId] })
      await qc.invalidateQueries({ queryKey: ['privacy-readiness', appId] })
      setNote('')
      toast.success(ok)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const r = q.data
  const open = r && (r.status === 'open' || r.status === 'in_progress')
  const api = dpdpApi(appId)
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{r ? r.kind_label : 'Privacy request'}</DialogTitle>
          <DialogDescription>
            {r ? `${r.subject_label ?? 'Erased person'} · received ${formatDateTime(r.created_at)} · due ${formatDate(r.due_at)}` : ''}
          </DialogDescription>
        </DialogHeader>
        {q.isLoading ? <LoadingRows rows={3} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : r && (
          <div className="space-y-4 text-sm">
            {r.message && <p className="whitespace-pre-line rounded-md border bg-muted/40 p-3">{r.message}</p>}
            {r.contact_id && <a className="text-primary underline" href={`/apps/${appId}/contacts/${r.contact_id}`}>Open contact</a>}
            {r.resolution_note && <p><span className="font-medium">Outcome:</span> {r.resolution_note}</p>}
            <div>
              <p className="mb-1 font-medium">Audit trail</p>
              <ol className="space-y-1 text-muted-foreground" data-testid="request-trail">
                {r.events?.map((e) => (
                  <li key={e.id}>
                    {formatDateTime(e.created_at)} · {TRAIL[e.action] ?? e.action.replace('status:', 'Status: ').replace('_', ' ')}
                    {' · '}{e.actor_type === 'staff' ? e.actor_name ?? 'A former member' : e.actor_type === 'contact' ? 'The person' : 'System'}
                    {e.note && ` · ${e.note}`}
                  </li>
                ))}
              </ol>
            </div>
            {open && (
              <>
                <Field label="Note (required to complete or decline)" htmlFor="rq-note">
                  <Textarea id="rq-note" rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
                </Field>
                {r.kind === 'erasure' && r.contact_id && (
                  <div className="space-y-2 rounded-md border border-danger-border p-3">
                    <p className="font-medium text-danger-strong">Erase this person's data</p>
                    <p className="text-muted-foreground">Removes their personal data everywhere. Counts and the consent history stay, without identifying them. Type ERASE to confirm.</p>
                    <div className="flex gap-2">
                      <Input aria-label="Type ERASE" value={confirm} onChange={(e) => setConfirm(e.target.value)} className="w-32" />
                      <Button variant="destructive" disabled={busy || confirm !== 'ERASE'} onClick={() => run(() => api.fulfilErasure(id, confirm), 'Data erased and request completed')}>
                        Erase and complete
                      </Button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        )}
        {open && (
          <DialogFooter className="flex-wrap gap-2">
            <Button variant="outline" disabled={busy || !note.trim()} onClick={() => run(() => api.addNote(id, note), 'Note added')}>Add note</Button>
            {r!.status === 'open' && <Button variant="outline" disabled={busy} onClick={() => run(() => api.setStatus(id, 'in_progress', note), 'Marked in progress')}>Start</Button>}
            <Button variant="outline" disabled={busy || !note.trim()} onClick={() => run(() => api.setStatus(id, 'rejected', note), 'Request declined')}>Decline</Button>
            <Button disabled={busy || !note.trim()} onClick={() => run(() => api.setStatus(id, 'completed', note), 'Request completed')}>Mark completed</Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  )
}
