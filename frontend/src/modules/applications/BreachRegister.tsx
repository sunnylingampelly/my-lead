/** Personal data breach register (DPDP Rules 2025, rule 7): record a breach, see the 72-hour deadline for the
 * detailed report to the Data Protection Board, tick off each step and copy the drafted report and notice. */
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Copy, Plus, ShieldAlert } from 'lucide-react'
import { dpdpApi, type Breach, type BreachInput } from '@/api/dpdp'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Textarea } from '@/components/ui/form-controls'
import { DateTimePicker } from '@/components/ui/date-picker'
import { Badge } from '@/components/ui/misc'
import { formatDateTime } from '@/lib/utils'
import { productName } from '@/lib/brand'

const STATUS: Record<Breach['status'], { label: string; variant: 'warning' | 'success' | 'secondary' }> = {
  open: { label: 'Open', variant: 'warning' },
  reported: { label: 'Reported', variant: 'success' },
  closed: { label: 'Closed', variant: 'secondary' },
}

function deadlineText(b: Breach): string {
  if (b.hours_left == null) return 'Report sent'
  if (b.overdue) return `Report overdue since ${formatDateTime(b.deadline)}`
  return `Report due in ${Math.max(0, Math.floor(b.hours_left))} h (${formatDateTime(b.deadline)})`
}

export function BreachRegisterCard({ appId }: { appId: string }) {
  const [params, setParams] = useSearchParams()
  const [creating, setCreating] = useState(false)
  const q = useQuery({ queryKey: ['privacy-breaches', appId], queryFn: () => dpdpApi(appId).breaches() })
  const openId = params.get('breach')
  const setOpen = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('breach', id)
    else next.delete('breach')
    setParams(next, { replace: true })
  }
  return (
    <Card id="privacy-breaches">
      <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>Breach register</CardTitle>
          <CardDescription>
            If personal data leaks or is lost, tell the people affected and the Data Protection Board without delay, and send the Board a detailed report within 72 hours. Record it here: we track the deadline, remind your privacy team and draft both texts.
          </CardDescription>
        </div>
        <Button size="sm" variant="outline" onClick={() => setCreating(true)} data-testid="breach-new">
          <Plus /> Record a breach
        </Button>
      </CardHeader>
      <CardContent>
        {q.isLoading ? <LoadingRows rows={2} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> :
          q.data!.items.length === 0 ? <p className="text-sm text-muted-foreground">No breaches recorded.</p> : (
            <ul className="divide-y" data-testid="breaches">
              {q.data!.items.map((b) => (
                <li key={b.id}>
                  <button type="button" className="flex w-full flex-wrap items-center gap-2 py-3 text-left text-sm hover:bg-muted/40" onClick={() => setOpen(b.id)}>
                    <Badge variant={STATUS[b.status].variant}>{STATUS[b.status].label}</Badge>
                    <span className="font-medium">{b.title}</span>
                    <span className={`ml-auto text-xs ${b.overdue ? 'font-semibold text-danger-strong' : 'text-muted-foreground'}`}>
                      {b.status === 'open' ? deadlineText(b) : `Found ${formatDateTime(b.detected_at)}`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
      </CardContent>
      {creating && q.data && (
        <BreachForm appId={appId} categories={q.data.categories} onClose={() => setCreating(false)} onCreated={(id) => { setCreating(false); setOpen(id) }} />
      )}
      {openId && q.data && <BreachDialog appId={appId} id={openId} categories={q.data.categories} onClose={() => setOpen(null)} />}
    </Card>
  )
}

/** datetime-local value (local time) <-> ISO. */
const toLocal = (iso: string | null | undefined) => {
  if (!iso) return ''
  const d = new Date(iso)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}
const fromLocal = (v: string) => (v ? new Date(v).toISOString() : null)

function BreachFields({ value, onChange, categories }: { value: BreachInput; onChange: (v: BreachInput) => void; categories: Record<string, string> }) {
  const set = (p: BreachInput) => onChange({ ...value, ...p })
  const cats = value.data_categories ?? []
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Short title" htmlFor="br-title" className="sm:col-span-2">
        <Input id="br-title" maxLength={200} value={value.title ?? ''} onChange={(e) => set({ title: e.target.value })} placeholder="Leads sheet shared publicly" />
      </Field>
      <Field label="When you found out" htmlFor="br-detected">
        <DateTimePicker id="br-detected" value={toLocal(value.detected_at)} onChange={(v) => set({ detected_at: fromLocal(v) ?? undefined })} />
      </Field>
      <Field label="When it happened (if known)" htmlFor="br-occurred">
        <DateTimePicker id="br-occurred" value={toLocal(value.occurred_at)} onChange={(v) => set({ occurred_at: fromLocal(v) })} placeholder="Not known" />
      </Field>
      <Field label="What happened" htmlFor="br-desc" className="sm:col-span-2">
        <Textarea id="br-desc" rows={3} maxLength={10000} value={value.description ?? ''} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <div className="sm:col-span-2">
        <p className="mb-1.5 text-sm font-medium">Personal data involved</p>
        <div className="flex flex-wrap gap-2">
          {Object.entries(categories).map(([k, label]) => (
            <label key={k} className="flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs">
              <input type="checkbox" checked={cats.includes(k)} onChange={(e) => set({ data_categories: e.target.checked ? [...cats, k] : cats.filter((c) => c !== k) })} />
              {label}
            </label>
          ))}
        </div>
      </div>
      <Field label="People affected (approx.)" htmlFor="br-people">
        <Input id="br-people" type="number" min={0} value={value.people_affected ?? ''} onChange={(e) => set({ people_affected: e.target.value === '' ? null : Number(e.target.value) })} />
      </Field>
      <div />
      <Field label="Likely consequences for them" htmlFor="br-cons" className="sm:col-span-2">
        <Textarea id="br-cons" rows={2} maxLength={5000} value={value.consequences ?? ''} onChange={(e) => set({ consequences: e.target.value })} />
      </Field>
      <Field label="What you've done to contain it and reduce the risk" htmlFor="br-measures" className="sm:col-span-2">
        <Textarea id="br-measures" rows={2} maxLength={5000} value={value.measures ?? ''} onChange={(e) => set({ measures: e.target.value })} />
      </Field>
    </div>
  )
}

function BreachForm({ appId, categories, onClose, onCreated }: { appId: string; categories: Record<string, string>; onClose: () => void; onCreated: (id: string) => void }) {
  const qc = useQueryClient()
  const [v, setV] = useState<BreachInput>({ data_categories: [] })
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try {
      const b = await dpdpApi(appId).createBreach(v)
      await qc.invalidateQueries({ queryKey: ['privacy-breaches', appId] })
      await qc.invalidateQueries({ queryKey: ['privacy-readiness', appId] })
      toast.success('Breach recorded. Your privacy team has been alerted.')
      onCreated(b.id)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Record a breach</DialogTitle>
          <DialogDescription>Record what you know now; you can add details later. The 72 hours count from when you found out.</DialogDescription>
        </DialogHeader>
        <BreachFields value={v} onChange={setV} categories={categories} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={busy} disabled={!v.title?.trim()} onClick={save} data-testid="breach-save">Record breach</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function CopyBlock({ title, text, testid }: { title: string; text: string; testid: string }) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <p className="font-medium">{title}</p>
        <Button size="sm" variant="ghost" onClick={() => navigator.clipboard.writeText(text).then(() => toast.success('Copied'), () => toast.error('Could not copy'))}>
          <Copy /> Copy
        </Button>
      </div>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md border bg-muted/40 p-3 text-xs" data-testid={testid}>{text}</pre>
    </div>
  )
}

function BreachDialog({ appId, id, categories, onClose }: { appId: string; id: string; categories: Record<string, string>; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['privacy-breach', appId, id], queryFn: () => dpdpApi(appId).breach(id) })
  const [edit, setEdit] = useState<BreachInput | null>(null)
  const [busy, setBusy] = useState(false)
  const api = dpdpApi(appId)
  const run = async (fn: () => Promise<Breach>, ok: string) => {
    setBusy(true)
    try {
      qc.setQueryData(['privacy-breach', appId, id], await fn())
      await qc.invalidateQueries({ queryKey: ['privacy-breaches', appId] })
      await qc.invalidateQueries({ queryKey: ['privacy-readiness', appId] })
      toast.success(ok)
      return true
    } catch (e) {
      toast.error(errorMessage(e))
      return false
    } finally {
      setBusy(false)
    }
  }
  const b = q.data
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{b?.title ?? 'Breach'}</DialogTitle>
          <DialogDescription>{b ? `Found ${formatDateTime(b.detected_at)}${b.created_by_name ? ` · recorded by ${b.created_by_name}` : ''}` : ''}</DialogDescription>
        </DialogHeader>
        {q.isLoading ? <LoadingRows rows={3} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : b && (
          edit ? (
            <BreachFields value={edit} onChange={setEdit} categories={categories} />
          ) : (
            <div className="space-y-4 text-sm">
              {b.status === 'open' && (
                <p className={`flex items-center gap-2 rounded-md border p-2 ${b.overdue ? 'border-danger-border text-danger-strong' : 'border-warning-border'}`} data-testid="breach-deadline">
                  <ShieldAlert className="size-4 shrink-0" /> {deadlineText(b)}
                </p>
              )}
              <ul className="space-y-1.5" data-testid="breach-steps">
                {b.steps.map((s) => (
                  <li key={s.key} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      aria-label={s.label}
                      checked={!!s.done_at}
                      disabled={busy}
                      onChange={(e) => run(() => api.breachStep(id, s.key, e.target.checked), e.target.checked ? `${s.label}: done` : 'Step reopened')}
                    />
                    <span className={s.done_at ? '' : 'text-muted-foreground'}>{s.label}</span>
                    {s.done_at && <span className="ml-auto text-xs text-muted-foreground">{formatDateTime(s.done_at)}</span>}
                  </li>
                ))}
              </ul>
              {b.board_report && <CopyBlock title="Draft report for the Data Protection Board" text={b.board_report} testid="breach-board-report" />}
              {b.people_notice && <CopyBlock title="Draft notice for the people affected" text={b.people_notice} testid="breach-people-notice" />}
              <p className="text-xs text-muted-foreground">Drafts to review and complete, not legal advice. {productName()} doesn't send anything to the Board for you.</p>
            </div>
          )
        )}
        {b && (
          <DialogFooter className="gap-2">
            {edit ? (
              <>
                <Button variant="outline" onClick={() => setEdit(null)}>Cancel</Button>
                <Button loading={busy} onClick={async () => { if (await run(() => api.updateBreach(id, edit), 'Saved')) setEdit(null) }}>Save</Button>
              </>
            ) : (
              <Button variant="outline" onClick={() => setEdit({ title: b.title, description: b.description, detected_at: b.detected_at, occurred_at: b.occurred_at, data_categories: b.data_categories, people_affected: b.people_affected, consequences: b.consequences, measures: b.measures })}>
                Edit details
              </Button>
            )}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  )
}
