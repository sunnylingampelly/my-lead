/** One cold email sequence: the emails (with variables and Write with AI), when and from which mailboxes they go,
 * the prospects in it, a review queue before first emails go out, and launch with the compliance acknowledgement. */
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Eye,
  Mail,
  MessageSquareReply,
  Pause,
  Play,
  Plus,
  Rocket,
  Send,
  Sparkles,
  ThumbsUp,
  Trash2,
  UserX,
} from 'lucide-react'
import { errorMessage } from '@/api/client'
import {
  ENROLLMENT_STATUS,
  type Enrollment,
  type OutreachMeta,
  oqk,
  outreachApi,
  type RenderedStep,
  type Sequence,
  SEQUENCE_STATUS,
  type SequenceStep,
  useApprovals,
  useEnrollment,
  useEnrollments,
  useMailboxes,
  useOutreachMeta,
  useSequence,
} from '@/api/outreach'
import { AiButton, DraftWithAiDialog } from '@/components/AiWriting'
import { Checkbox, Pagination, StatCard } from '@/components/audience'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { ConfirmDialog, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { TimePicker } from '@/components/ui/date-picker'
import { Badge } from '@/components/ui/misc'
import { Sheet } from '@/components/ui/sheet'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { cn, formatDateTime, timeAgo } from '@/lib/utils'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const ZONES = ['Asia/Kolkata', 'Asia/Dubai', 'Asia/Singapore', 'Europe/London', 'Europe/Berlin', 'America/New_York', 'America/Chicago', 'America/Los_Angeles', 'Australia/Sydney', 'UTC']
const REPLY_CLASS: Record<string, string> = {
  interested: 'Interested',
  not_interested: 'Not interested',
  out_of_office: 'Out of office',
  unsubscribe: 'Asked to stop',
  other: 'Replied',
}
const pct = (n: number) => `${Math.round(n * 1000) / 10}%`

export function SequenceDetailPage() {
  const { app, can } = useWorkspace()
  const appId = app!.id
  const write = can('outreach.write')
  const { sequenceId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useSequence(appId, sequenceId)
  const meta = useOutreachMeta(appId)
  const [tab, setTab] = useState('emails')
  const [launching, setLaunching] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [busy, setBusy] = useState(false)
  const api = outreachApi(appId)

  if (q.isLoading || meta.isLoading) return <LoadingRows rows={6} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (meta.isError || !meta.data) return <ErrorState error={meta.error} onRetry={() => meta.refetch()} />
  const s = q.data
  const st = s.stats
  const refresh = () => qc.invalidateQueries({ queryKey: oqk.all(appId) })
  const toggle = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      toast.success(done)
      await refresh()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const remove = async () => {
    setBusy(true)
    try {
      await api.deleteSequence(s.id)
      await refresh()
      toast.success('Sequence deleted')
      navigate(`/apps/${appId}/prospects?tab=sequences`)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(false)
    }
  }
  const review = st.pending_approval + st.needs_attention

  return (
    <>
      <PageHeader
        title={s.name}
        breadcrumbs={[{ label: 'Prospects', to: `/apps/${appId}/prospects` }, { label: 'Sequences', to: `/apps/${appId}/prospects?tab=sequences` }, { label: s.name }]}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <Badge variant={SEQUENCE_STATUS[s.status].variant}>{SEQUENCE_STATUS[s.status].label}</Badge>
            <span>{s.window_label}</span>
          </span>
        }
        actions={
          write && (
            <>
              {s.status === 'draft' && (
                <Button onClick={() => setLaunching(true)} data-testid="launch-sequence">
                  <Rocket /> Launch
                </Button>
              )}
              {s.status === 'active' && (
                <Button variant="outline" disabled={busy} onClick={() => toggle(() => api.pause(s.id), 'Sequence paused')} data-testid="pause-sequence">
                  <Pause /> Pause
                </Button>
              )}
              {s.status === 'paused' && (
                <Button disabled={busy} onClick={() => toggle(() => api.resume(s.id), 'Sequence resumed')} data-testid="resume-sequence">
                  <Play /> Resume
                </Button>
              )}
              <Button variant="ghost" size="icon" aria-label="Delete sequence" title="Delete sequence" onClick={() => setDeleting(true)}>
                <Trash2 />
              </Button>
            </>
          )
        }
      />
      <div className="mb-2 grid grid-cols-2 gap-3 md:grid-cols-5" data-testid="sequence-stats">
        <StatCard label="Prospects" value={st.enrolled} icon={Mail} hint={`${st.contacted} emailed`} />
        <StatCard label="Emails sent" value={st.sent} icon={Send} hint="From your mailboxes" />
        <StatCard label="Replies" value={st.replied} icon={MessageSquareReply} hint={st.contacted ? `${pct(st.reply_rate)} reply rate` : 'No emails yet'} tone="success" />
        <StatCard label="Interested" value={st.interested} icon={ThumbsUp} hint="Positive replies" tone="success" />
        <StatCard label="Bounced · unsubscribed" value={`${st.bounced} · ${st.unsubscribed}`} icon={UserX} hint="Added to do not contact" tone="warning" />
      </div>
      <p className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>{meta.data.tracking_note}</span>
        <Link to={`/apps/${appId}/prospects?tab=results&sequence=${s.id}`} className="font-medium text-primary hover:underline" data-testid="sequence-results-link">
          See results by day and by step →
        </Link>
      </p>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="emails">Emails</TabsTrigger>
          <TabsTrigger value="settings">Schedule and mailboxes</TabsTrigger>
          <TabsTrigger value="prospects">Prospects ({st.enrolled})</TabsTrigger>
          <TabsTrigger value="review" data-testid="review-tab">
            Review{review > 0 ? ` (${review})` : ''}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="emails" className="mt-4">
          <StepsEditor appId={appId} seq={s} meta={meta.data} write={write} />
        </TabsContent>
        <TabsContent value="settings" className="mt-4">
          <SettingsEditor appId={appId} seq={s} write={write} />
        </TabsContent>
        <TabsContent value="prospects" className="mt-4">
          <EnrollmentsTab appId={appId} seq={s} meta={meta.data} write={write} />
        </TabsContent>
        <TabsContent value="review" className="mt-4">
          <ReviewTab appId={appId} seq={s} write={write} />
        </TabsContent>
      </Tabs>
      {launching && <LaunchDialog appId={appId} seq={s} meta={meta.data} onClose={() => setLaunching(false)} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${s.name}?`}
        description="The sequence, its prospects list and its send history are deleted. Do-not-contact entries and replies in your inbox stay."
        confirmLabel="Delete"
        destructive
        loading={busy}
        onConfirm={remove}
      />
    </>
  )
}

// ------------------------------------------------------------------ emails

function StepsEditor({ appId, seq, meta, write }: { appId: string; seq: Sequence; meta: OutreachMeta; write: boolean }) {
  const qc = useQueryClient()
  const blank: SequenceStep = { subject: '', body: '', delay_days: 3 }
  const [steps, setSteps] = useState<SequenceStep[]>(() => (seq.steps.length ? seq.steps : [{ ...blank, delay_days: 0 }]))
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [drafting, setDrafting] = useState<number | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const focused = useRef<{ el: HTMLInputElement | HTMLTextAreaElement; step: number; field: 'subject' | 'subject_b' | 'body' } | null>(null)
  useEffect(() => {
    if (!dirty) setSteps(seq.steps.length ? seq.steps : [{ subject: '', body: '', delay_days: 0 }])
  }, [seq.steps, dirty])

  const update = (i: number, patch: Partial<SequenceStep>) => {
    setSteps((xs) => xs.map((x, j) => (j === i ? { ...x, ...patch } : x)))
    setDirty(true)
  }
  const insert = (key: string) => {
    const f = focused.current
    if (!f) {
      toast.info('Click in a subject or body first')
      return
    }
    const token = key === 'first_name' ? '{{first_name|there}}' : key === 'personal_line' ? '{{personal_line|}}' : `{{${key}}}`
    const v = f.el.value
    const a = f.el.selectionStart ?? v.length
    const b = f.el.selectionEnd ?? v.length
    update(f.step, { [f.field]: v.slice(0, a) + token + v.slice(b) })
    requestAnimationFrame(() => {
      f.el.focus()
      f.el.setSelectionRange(a + token.length, a + token.length)
    })
  }
  const move = (i: number, d: -1 | 1) => {
    setSteps((xs) => {
      const ys = [...xs]
      ;[ys[i], ys[i + d]] = [ys[i + d], ys[i]]
      return ys.map((x, j) => (j === 0 ? { ...x, delay_days: 0 } : x))
    })
    setDirty(true)
  }
  const save = async () => {
    setSaving(true)
    try {
      await outreachApi(appId).updateSequence(seq.id, { steps: steps.map((x, i) => ({ ...x, delay_days: i === 0 ? 0 : x.delay_days })) })
      setDirty(false)
      toast.success('Emails saved')
      await qc.invalidateQueries({ queryKey: oqk.sequence(appId, seq.id) })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }
  const sent = seq.stats.sent > 0

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" data-testid="variables">
        <span className="text-xs text-muted-foreground">Insert:</span>
        {meta.variables.map((v) => (
          <button
            key={v.key}
            type="button"
            disabled={!write}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => insert(v.key)}
            className="rounded-full border bg-card px-2 py-0.5 text-xs hover:bg-muted disabled:opacity-50"
          >
            {v.label}
          </button>
        ))}
        <span className="text-xs text-muted-foreground">
          Write a fallback after a bar: <code>{'{{first_name|there}}'}</code>. A variable with no value and no fallback holds that email for you to fix.
        </span>
      </div>
      {steps.map((st, i) => (
        <Card key={i} className="p-4" data-testid="step-card">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <span className="font-medium">{i === 0 ? 'First email' : `Follow-up ${i}`}</span>
            {i > 0 && (
              <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
                sent
                <Input
                  type="number"
                  aria-label={`Days before follow-up ${i}`}
                  className="h-8 w-16"
                  min={0}
                  max={60}
                  disabled={!write}
                  value={st.delay_days}
                  onChange={(e) => update(i, { delay_days: Math.max(0, Math.min(60, Number(e.target.value) || 0)) })}
                />
                days after the previous email if there is no reply
              </span>
            )}
            {write && (
              <div className="ml-auto flex gap-1">
                <AiButton label="Write with AI" onClick={() => setDrafting(i)} testId={`ai-step-${i}`} />
                <Button size="icon" variant="ghost" aria-label="Move up" disabled={i < 2} onClick={() => move(i, -1)}>
                  <ArrowUp />
                </Button>
                <Button size="icon" variant="ghost" aria-label="Move down" disabled={i === 0 || i === steps.length - 1} onClick={() => move(i, 1)}>
                  <ArrowDown />
                </Button>
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label="Remove email"
                  disabled={steps.length === 1}
                  onClick={() => {
                    setSteps((xs) => xs.filter((_, j) => j !== i).map((x, j) => (j === 0 ? { ...x, delay_days: 0 } : x)))
                    setDirty(true)
                  }}
                >
                  <Trash2 />
                </Button>
              </div>
            )}
          </div>
          <div className="space-y-3">
            <Field label="Subject" htmlFor={`step-${i}-subject`} hint={i > 0 ? 'Leave empty to reply in the same thread (“Re: …”).' : undefined}>
              <Input
                id={`step-${i}-subject`}
                maxLength={300}
                disabled={!write}
                value={st.subject}
                placeholder={i === 0 ? 'Quick question, {{company}}' : 'Re: (same thread)'}
                onFocus={(e) => (focused.current = { el: e.currentTarget, step: i, field: 'subject' })}
                onChange={(e) => update(i, { subject: e.target.value })}
              />
            </Field>
            {st.subject_b !== undefined ? (
              <Field
                label="Subject B (A/B test)"
                htmlFor={`step-${i}-subject-b`}
                hint="Half the people get this subject instead. Results compare the reply rate of each and mark the winner."
              >
                <div className="flex gap-2">
                  <Input
                    id={`step-${i}-subject-b`}
                    data-testid={`step-${i}-subject-b`}
                    maxLength={300}
                    disabled={!write}
                    value={st.subject_b}
                    placeholder="Idea for {{company}}"
                    onFocus={(e) => (focused.current = { el: e.currentTarget, step: i, field: 'subject_b' })}
                    onChange={(e) => update(i, { subject_b: e.target.value })}
                  />
                  {write && (
                    <Button variant="ghost" size="sm" onClick={() => update(i, { subject_b: undefined })}>
                      Stop test
                    </Button>
                  )}
                </div>
              </Field>
            ) : (
              write && (
                <button
                  type="button"
                  className="text-xs font-medium text-primary hover:underline"
                  data-testid={`ab-step-${i}`}
                  onClick={() => update(i, { subject_b: '' })}
                >
                  + A/B test the subject
                </button>
              )
            )}
            <Field label="Email" htmlFor={`step-${i}-body`}>
              <Textarea
                id={`step-${i}-body`}
                rows={i === 0 ? 9 : 5}
                maxLength={10000}
                disabled={!write}
                value={st.body}
                placeholder={'Hi {{first_name|there}},\n\n{{personal_line|}}\n\n…'}
                onFocus={(e) => (focused.current = { el: e.currentTarget, step: i, field: 'body' })}
                onChange={(e) => update(i, { body: e.target.value })}
              />
            </Field>
          </div>
        </Card>
      ))}
      <p className="text-xs text-muted-foreground">
        Each email is sent as plain text with a simple HTML version, your mailbox signature, your postal address and an unsubscribe link (added
        automatically). Keep them short and personal; avoid images and attachments.
      </p>
      <div className="flex flex-wrap gap-2">
        {write && steps.length < 10 && (
          <Button
            variant="outline"
            onClick={() => {
              setSteps((xs) => [...xs, { subject: '', body: '', delay_days: 3 }])
              setDirty(true)
            }}
            data-testid="add-step"
          >
            <Plus /> Add follow-up
          </Button>
        )}
        <Button variant="outline" onClick={() => setPreviewing(true)} disabled={dirty || !seq.steps.length} title={dirty ? 'Save first' : undefined} data-testid="preview-sequence">
          <Eye /> Preview
        </Button>
        {write && (
          <Button className="ml-auto" onClick={save} disabled={!dirty || saving || steps.some((x) => !x.body.trim())} loading={saving} data-testid="save-steps">
            Save emails
          </Button>
        )}
      </div>
      {sent && <p className="text-xs text-muted-foreground">Edits apply to emails that haven’t been sent yet.</p>}
      {drafting !== null && (
        <DraftWithAiDialog
          appId={appId}
          purpose="outreach"
          format="text"
          open
          replaces={!!steps[drafting]?.body.trim()}
          onOpenChange={(o) => !o && setDrafting(null)}
          onDraft={(d) => {
            const i = drafting
            update(i, { body: d.text ?? steps[i].body, ...(d.subject && (i === 0 || steps[i].subject) ? { subject: d.subject } : {}) })
            setDrafting(null)
          }}
        />
      )}
      {previewing && <PreviewDialog appId={appId} seq={seq} onClose={() => setPreviewing(false)} />}
    </div>
  )
}

function PreviewDialog({ appId, seq, onClose, enrollmentId }: { appId: string; seq: Sequence; onClose: () => void; enrollmentId?: string }) {
  const [data, setData] = useState<{ enrollment: Enrollment | null; steps: RenderedStep[]; sample?: boolean } | null>(null)
  useEffect(() => {
    outreachApi(appId)
      .preview(seq.id, enrollmentId)
      .then(setData)
      .catch((e) => toast.error(errorMessage(e)))
  }, [appId, seq.id, enrollmentId])
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Preview</DialogTitle>
          <DialogDescription>
            {data?.enrollment ? `As ${data.enrollment.name ?? data.enrollment.email} at ${data.enrollment.company?.name ?? 'their company'} would get it.` : 'With sample values; add prospects to preview a real one.'}
          </DialogDescription>
        </DialogHeader>
        {!data ? <LoadingRows rows={3} /> : <RenderedSteps steps={data.steps} />}
      </DialogContent>
    </Dialog>
  )
}

function RenderedSteps({ steps }: { steps: RenderedStep[] }) {
  return (
    <div className="space-y-3" data-testid="rendered-steps">
      {steps.map((r) => (
        <div key={r.step} className="rounded-md border">
          <div className="border-b bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <div>
              <span className="font-medium text-foreground">{r.step === 0 ? 'First email' : `Follow-up ${r.step}`}</span>
              {r.step > 0 && ` · ${r.delay_days} days later`}
            </div>
            <div>
              From: {r.from ? `${r.from.name} <${r.from.email}>` : 'No mailbox chosen yet'} · To: {r.to}
            </div>
            <div className="text-sm text-foreground">Subject: {r.subject || '(empty)'}</div>
          </div>
          <pre className="whitespace-pre-wrap break-words px-3 py-2 font-sans text-sm">{r.text}</pre>
          {r.missing.length > 0 && (
            <div className="flex gap-1.5 border-t bg-warning-soft px-3 py-1.5 text-xs text-warning-strong">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> No value for {r.missing.map((m) => `{{${m}}}`).join(', ')}: this email waits until you add a value or a fallback.
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ settings

function SettingsEditor({ appId, seq, write }: { appId: string; seq: Sequence; write: boolean }) {
  const qc = useQueryClient()
  const mailboxes = useMailboxes(appId)
  const pick = (x: Sequence) => ({
    mailbox_ids: x.mailbox_ids,
    timezone: x.timezone,
    send_days: x.send_days,
    window_start: x.window_start,
    window_end: x.window_end,
    include_guessed: x.include_guessed,
    review_first: x.review_first,
    ai_classify: x.ai_classify,
    footer: x.footer ?? '',
    name: x.name,
  })
  const [f, setF] = useState(() => pick(seq))
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (!dirty) setF(pick(seq))
  }, [seq, dirty])
  const set = (patch: Partial<typeof f>) => {
    setF((x) => ({ ...x, ...patch }))
    setDirty(true)
  }
  const save = async () => {
    setSaving(true)
    try {
      await outreachApi(appId).updateSequence(seq.id, { ...f, footer: f.footer.trim() || null, name: f.name.trim() })
      setDirty(false)
      toast.success('Settings saved')
      await qc.invalidateQueries({ queryKey: oqk.all(appId) })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }
  const zones = ZONES.includes(f.timezone) ? ZONES : [f.timezone, ...ZONES]
  const toggleDay = (d: number) => set({ send_days: f.send_days.includes(d) ? f.send_days.filter((x) => x !== d) : [...f.send_days, d].sort() })
  const toggleMb = (id: string) => set({ mailbox_ids: f.mailbox_ids.includes(id) ? f.mailbox_ids.filter((x) => x !== id) : [...f.mailbox_ids, id] })

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="space-y-4 p-4">
        <h3 className="font-medium">Send from</h3>
        {mailboxes.isLoading ? (
          <LoadingRows rows={2} />
        ) : !mailboxes.data?.length ? (
          <p className="text-sm text-muted-foreground">
            No mailboxes yet. Connect one in <Link className="text-primary hover:underline" to={`/apps/${appId}/prospects?tab=mailboxes`}>Mailboxes</Link>.
          </p>
        ) : (
          <div className="space-y-2" data-testid="sequence-mailboxes">
            {mailboxes.data.map((m) => (
              <label key={m.id} className="flex items-center gap-2 text-sm">
                <Checkbox checked={f.mailbox_ids.includes(m.id)} disabled={!write} onChange={() => toggleMb(m.id)} />
                <span>{m.email}</span>
                {m.status !== 'active' && <Badge variant="warning">{m.status === 'paused' ? 'Paused' : 'Sign-in failed'}</Badge>}
                <span className="text-xs text-muted-foreground">up to {m.cap_today} today</span>
              </label>
            ))}
            <p className="text-xs text-muted-foreground">With more than one, emails rotate between them. A prospect’s follow-ups come from the same mailbox.</p>
          </div>
        )}
        <Field label="Footer for this sequence" htmlFor="seq-footer" hint="Your business name and postal address. Leave empty to use each mailbox’s footer. Required before launch.">
          <Textarea id="seq-footer" rows={2} maxLength={1000} disabled={!write} value={f.footer} onChange={(e) => set({ footer: e.target.value })} />
        </Field>
        <Field label="Name" htmlFor="seq-rename">
          <Input id="seq-rename" maxLength={120} disabled={!write} value={f.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
      </Card>
      <Card className="space-y-4 p-4">
        <h3 className="font-medium">When</h3>
        <Field label="Time zone" htmlFor="seq-tz">
          <Select id="seq-tz" disabled={!write} value={f.timezone} onChange={(e) => set({ timezone: e.target.value })}>
            {zones.map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </Select>
        </Field>
        <div>
          <div className="mb-1.5 text-sm font-medium">Days</div>
          <div className="flex flex-wrap gap-1.5" data-testid="send-days">
            {DAYS.map((d, i) => (
              <button
                key={d}
                type="button"
                disabled={!write}
                aria-pressed={f.send_days.includes(i)}
                onClick={() => toggleDay(i)}
                className={cn('rounded-md border px-2.5 py-1 text-xs', f.send_days.includes(i) ? 'border-primary bg-accent text-accent-foreground' : 'bg-card text-muted-foreground')}
              >
                {d}
              </button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="From" htmlFor="seq-start">
            <TimePicker id="seq-start" disabled={!write} value={f.window_start} onChange={(window_start) => set({ window_start })} />
          </Field>
          <Field label="Until" htmlFor="seq-end">
            <TimePicker id="seq-end" disabled={!write} value={f.window_end} onChange={(window_end) => set({ window_end })} />
          </Field>
        </div>
        <Toggle checked={f.review_first} disabled={!write} onChange={(v) => set({ review_first: v })} label="Review each first email before it goes" hint="First emails wait in Review until you approve them. Follow-ups go on their own." />
        <Toggle checked={f.include_guessed} disabled={!write} onChange={(v) => set({ include_guessed: v })} label="Include guessed emails" hint="Addresses built from a name pattern (not published) bounce more often. Off by default." />
        <Toggle checked={f.ai_classify} disabled={!write} onChange={(v) => set({ ai_classify: v })} label="Sort replies with AI" hint="Without it, replies are sorted with simple rules. With it, each reply is read by AI and charged to your wallet." />
      </Card>
      {write && (
        <div className="lg:col-span-2">
          <Button onClick={save} disabled={!dirty || saving || !f.send_days.length || !f.name.trim()} loading={saving} data-testid="save-settings">
            Save settings
          </Button>
        </div>
      )}
    </div>
  )
}

function Toggle({ checked, disabled, onChange, label, hint }: { checked: boolean; disabled?: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <Checkbox checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-0.5" />
      <span>
        {label}
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </span>
    </label>
  )
}

// ------------------------------------------------------------------ launch

function LaunchDialog({ appId, seq, meta, onClose }: { appId: string; seq: Sequence; meta: OutreachMeta; onClose: () => void }) {
  const qc = useQueryClient()
  const [ack, setAck] = useState(false)
  const [busy, setBusy] = useState(false)
  const needAck = !meta.acknowledgement.accepted
  const launch = async () => {
    setBusy(true)
    try {
      await outreachApi(appId).launch(seq.id, ack || !needAck)
      toast.success(seq.review_first ? 'Launched. First emails wait in Review for your approval.' : 'Launched. Emails go out in the send window.')
      await qc.invalidateQueries({ queryKey: oqk.all(appId) })
      onClose()
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Launch {seq.name}</DialogTitle>
          <DialogDescription>
            {seq.stats.enrolled} prospects · {seq.steps.length} {seq.steps.length === 1 ? 'email' : 'emails'} · {seq.window_label}
          </DialogDescription>
        </DialogHeader>
        <div className="rounded-md border bg-muted/40 p-3 text-xs text-muted-foreground" data-testid="legal-note">
          {meta.legal_note}
        </div>
        {needAck ? (
          <label className="flex items-start gap-2 text-sm" data-testid="ack">
            <Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)} className="mt-0.5" />
            <span>{meta.statement}</span>
          </label>
        ) : (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <CheckCircle2 className="size-3.5 text-success-strong" />
            Acknowledged{meta.acknowledgement.by ? ` by ${meta.acknowledgement.by}` : ''}
            {meta.acknowledgement.accepted_at ? ` on ${formatDateTime(meta.acknowledgement.accepted_at)}` : ''}.
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={launch} disabled={busy || (needAck && !ack)} loading={busy} data-testid="confirm-launch">
            <Rocket /> Launch
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ------------------------------------------------------------------ prospects

const FILTERS: { value: string; label: string }[] = [
  { value: '', label: 'Everyone' },
  { value: 'active', label: 'In sequence' },
  { value: 'pending_approval', label: 'Needs review' },
  { value: 'needs_attention', label: 'Needs attention' },
  { value: 'replied', label: 'Replied' },
  { value: 'bounced', label: 'Bounced' },
  { value: 'unsubscribed', label: 'Unsubscribed' },
  { value: 'completed', label: 'Finished' },
  { value: 'stopped', label: 'Stopped' },
]

function EnrollmentsTab({ appId, seq, meta, write }: { appId: string; seq: Sequence; meta: OutreachMeta; write: boolean }) {
  const qc = useQueryClient()
  const [f, setF] = useState<{ status?: string; q?: string; page: number; page_size: number }>({ page: 1, page_size: 25 })
  const q = useEnrollments(appId, seq.id, f)
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const lines = async () => {
    setBusy(true)
    try {
      const r = await outreachApi(appId).personalLines(seq.id)
      toast.success(r.queued ? `Writing ${r.queued} personal ${r.queued === 1 ? 'line' : 'lines'}…` : 'Everyone already has a personal line')
      setTimeout(() => qc.invalidateQueries({ queryKey: oqk.sequence(appId, seq.id) }), 4000)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input className="w-full sm:w-64" placeholder="Search email" aria-label="Search prospects" value={f.q ?? ''} onChange={(e) => setF((x) => ({ ...x, page: 1, q: e.target.value || undefined }))} />
        <Select aria-label="Status" className="w-auto" value={f.status ?? ''} onChange={(e) => setF((x) => ({ ...x, page: 1, status: e.target.value || undefined }))}>
          {FILTERS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
        {write && seq.stats.enrolled > 0 && (
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            disabled={busy}
            onClick={lines}
            title={meta.ai_simulated ? 'Sample lines for now: AI is not turned on, nothing is charged' : 'Charged to your wallet per line'}
            data-testid="personal-lines"
          >
            <Sparkles /> Write personal lines with AI
          </Button>
        )}
      </div>
      <p className="mb-3 text-xs text-muted-foreground">
        Add prospects from the Companies tab of Prospects (select companies, then “Add to sequence”). A personal line is one sentence about the company,
        written from what its own website says, used with <code>{'{{personal_line}}'}</code>.
      </p>
      {q.isLoading ? (
        <LoadingRows rows={5} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !q.data?.items.length ? (
        <EmptyState icon={Mail} title={f.status || f.q ? 'Nobody matches' : 'No prospects in this sequence yet'} description={f.status || f.q ? undefined : 'Select companies in your prospect results and choose “Add to sequence”.'} />
      ) : (
        <Card className="overflow-hidden">
          <Table>
            <THead>
              <TR>
                <TH>Prospect</TH>
                <TH>Status</TH>
                <TH className="hidden md:table-cell">Progress</TH>
                <TH className="hidden lg:table-cell">Mailbox</TH>
              </TR>
            </THead>
            <TBody>
              {q.data.items.map((e) => (
                <TR key={e.id} className="cursor-pointer" onClick={() => setOpen(e.id)} data-testid="enrollment-row">
                  <TD>
                    <div className="font-medium">{e.name ?? e.email}</div>
                    <div className="text-xs text-muted-foreground">
                      {e.email}
                      {e.company ? ` · ${e.company.name}` : ''}
                      {e.guessed ? ' · guessed' : ''}
                    </div>
                  </TD>
                  <TD>
                    <Badge variant={ENROLLMENT_STATUS[e.status].variant}>{ENROLLMENT_STATUS[e.status].label}</Badge>
                    {e.reply_class && <div className="mt-0.5 text-xs text-muted-foreground">{REPLY_CLASS[e.reply_class]}</div>}
                    {e.attention && <div className="mt-0.5 max-w-xs text-xs text-warning-strong">{e.attention}</div>}
                  </TD>
                  <TD className="hidden md:table-cell text-sm">
                    {Math.min(e.current_step, seq.steps.length)} of {seq.steps.length} sent
                    {e.next_send_at && <div className="text-xs text-muted-foreground">Next: {formatDateTime(e.next_send_at)}</div>}
                  </TD>
                  <TD className="hidden lg:table-cell text-xs text-muted-foreground">{e.mailbox?.email ?? '—'}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <div className="border-t px-4 py-2">
            <Pagination page={f.page} pageSize={f.page_size} total={q.data.total} onPage={(p) => setF((x) => ({ ...x, page: p }))} />
          </div>
        </Card>
      )}
      <EnrollmentSheet appId={appId} id={open} write={write} onClose={() => setOpen(null)} />
    </>
  )
}

function EnrollmentSheet({ appId, id, write, onClose }: { appId: string; id: string | null; write: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useEnrollment(appId, id)
  const [busy, setBusy] = useState(false)
  const [confirmRemove, setConfirmRemove] = useState(false)
  const [line, setLine] = useState<string | null>(null)
  const [subject, setSubject] = useState<string | null>(null)
  const [body, setBody] = useState<string | null>(null)
  useEffect(() => {
    setLine(null)
    setSubject(null)
    setBody(null)
  }, [id])
  const e = q.data
  const api = outreachApi(appId)
  const run = async (fn: () => Promise<unknown>, done: string, close = false) => {
    setBusy(true)
    try {
      await fn()
      toast.success(done)
      await qc.invalidateQueries({ queryKey: oqk.all(appId) })
      if (close) onClose()
    } catch (err) {
      toast.error(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  const editable = !!e && e.current_step === 0 && ['queued', 'pending_approval', 'needs_attention'].includes(e.status)
  const first = e?.steps[0]
  const saveEdits = () =>
    run(async () => {
      await api.updateEnrollment(e!.id, {
        ...(line !== null ? { personal_line: line } : {}),
        ...(subject !== null ? { subject } : {}),
        ...(body !== null ? { body } : {}),
      })
      setLine(null)
      setSubject(null)
      setBody(null)
    }, 'Saved')
  const changed = line !== null || subject !== null || body !== null

  return (
    <Sheet
      open={!!id}
      onOpenChange={(o) => !o && onClose()}
      title={e ? e.name ?? e.email : 'Prospect'}
      description={e ? `${e.email}${e.company ? ` · ${e.company.name}` : ''}` : undefined}
      className="sm:max-w-xl"
      footer={
        e &&
        write && (
          <div className="flex flex-wrap gap-2">
            {e.status === 'pending_approval' && (
              <Button disabled={busy || changed} onClick={() => run(() => api.approve(e.id), 'Approved')} data-testid="sheet-approve">
                <CheckCircle2 /> Approve
              </Button>
            )}
            {e.status === 'needs_attention' && (
              <Button variant="outline" disabled={busy} onClick={() => run(() => api.resumeEnrollment(e.id), 'Checked again')}>
                <Play /> Try again
              </Button>
            )}
            {['queued', 'pending_approval', 'active', 'needs_attention'].includes(e.status) && (
              <Button variant="outline" disabled={busy} onClick={() => run(() => api.stop(e.id), 'Stopped')}>
                <Pause /> Stop
              </Button>
            )}
            {e.status === 'stopped' && (
              <Button variant="outline" disabled={busy} onClick={() => run(() => api.resumeEnrollment(e.id), 'Resumed')}>
                <Play /> Resume
              </Button>
            )}
            <Button variant="ghost" className="ml-auto" disabled={busy} onClick={() => setConfirmRemove(true)}>
              <Trash2 /> Remove
            </Button>
          </div>
        )
      }
    >
      {!e ? (
        <LoadingRows rows={4} />
      ) : (
        <div className="space-y-5 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={ENROLLMENT_STATUS[e.status].variant}>{ENROLLMENT_STATUS[e.status].label}</Badge>
            {e.reply_class && <Badge variant="outline">{REPLY_CLASS[e.reply_class]}</Badge>}
            {e.contact_id && (
              <Link className="text-xs text-primary hover:underline" to={`/apps/${appId}/audience/contacts/${e.contact_id}`}>
                Open in CRM
              </Link>
            )}
          </div>
          {e.attention && (
            <div className="flex gap-2 rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-strong">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {e.attention}
            </div>
          )}
          {e.stop_reason && <p className="text-xs text-muted-foreground">Stopped: {e.stop_reason}</p>}
          <Field label="Personal line" htmlFor="enr-line" hint={e.personal_line_status === 'pending' ? 'Writing…' : 'One sentence about them, used with {{personal_line}}.'}>
            <Textarea id="enr-line" rows={2} maxLength={300} disabled={!write || e.status === 'replied'} value={line ?? e.personal_line ?? ''} onChange={(ev) => setLine(ev.target.value)} />
          </Field>
          {editable && first && (
            <div className="space-y-3 rounded-md border p-3">
              <div className="text-xs font-medium text-muted-foreground">First email for this prospect only</div>
              <Field label="Subject" htmlFor="enr-subject">
                <Input id="enr-subject" maxLength={300} disabled={!write} value={subject ?? first.subject} onChange={(ev) => setSubject(ev.target.value)} />
              </Field>
              <Field label="Email" htmlFor="enr-body">
                <Textarea id="enr-body" rows={8} maxLength={10000} disabled={!write} value={body ?? first.body} onChange={(ev) => setBody(ev.target.value)} />
              </Field>
            </div>
          )}
          {write && changed && (
            <Button size="sm" onClick={saveEdits} disabled={busy} data-testid="save-enrollment">
              Save changes
            </Button>
          )}
          <div>
            <div className="mb-2 font-medium">Emails</div>
            <RenderedSteps steps={e.steps} />
          </div>
          {e.messages.length > 0 && (
            <div>
              <div className="mb-2 font-medium">Sent</div>
              <ul className="space-y-1 text-xs">
                {e.messages.map((m) => (
                  <li key={m.id} className="flex justify-between gap-2">
                    <span>
                      {m.step === 0 ? 'First email' : `Follow-up ${m.step}`} · {m.status}
                      {m.error ? ` · ${m.error}` : ''}
                    </span>
                    <span className="text-muted-foreground">{m.sent_at ? timeAgo(m.sent_at) : ''}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {e.replies.length > 0 && (
            <div>
              <div className="mb-2 font-medium">Replies</div>
              <div className="space-y-2">
                {e.replies.map((r) => (
                  <div key={r.id} className="rounded-md border p-2 text-xs">
                    <div className="mb-1 flex justify-between text-muted-foreground">
                      <span>{r.kind === 'bounce' ? 'Bounce' : r.kind === 'auto_reply' ? 'Automatic reply' : REPLY_CLASS[r.classification ?? 'other'] ?? 'Reply'}</span>
                      <span>{timeAgo(r.received_at)}</span>
                    </div>
                    <div className="whitespace-pre-wrap">{r.body}</div>
                    {r.thread_id && (
                      <Link className="mt-1 inline-block text-primary hover:underline" to={`/apps/${appId}/chat/inbox?e=${r.thread_id}`}>
                        Open in inbox
                      </Link>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        title="Remove from this sequence?"
        description="No more emails go to them from this sequence. Emails already sent stay sent."
        confirmLabel="Remove"
        destructive
        loading={busy}
        onConfirm={() => e && run(() => api.remove(e.id), 'Removed', true).then(() => setConfirmRemove(false))}
      />
    </Sheet>
  )
}

// ------------------------------------------------------------------ review

function ReviewTab({ appId, seq, write }: { appId: string; seq: Sequence; write: boolean }) {
  const qc = useQueryClient()
  const q = useApprovals(appId, seq.id)
  const [selected, setSelected] = useState<string[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const api = outreachApi(appId)
  const items = q.data?.items ?? []
  const run = async (fn: () => Promise<unknown>, done: (r: unknown) => string) => {
    setBusy(true)
    try {
      const r = await fn()
      toast.success(done(r))
      setSelected([])
      await qc.invalidateQueries({ queryKey: oqk.all(appId) })
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const approveMany = (ids?: string[]) =>
    run(
      () => api.approveAll(seq.id, ids),
      (r) => {
        const x = r as { approved: number; needs_attention: number }
        return `${x.approved} approved${x.needs_attention ? `, ${x.needs_attention} need attention` : ''}`
      },
    )

  if (q.isLoading) return <LoadingRows rows={4} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <p className="text-sm text-muted-foreground">
          {seq.review_first ? 'First emails wait here until you approve them. Follow-ups go on their own.' : 'Prospects who need a value or a fix wait here.'}
          {seq.status === 'draft' && ' Launch the sequence to start reviewing.'}
        </p>
        {write && items.length > 0 && (
          <div className="ml-auto flex gap-2">
            {selected.length > 0 && (
              <Button variant="outline" size="sm" disabled={busy} onClick={() => approveMany(selected)}>
                Approve {selected.length}
              </Button>
            )}
            <Button size="sm" disabled={busy} onClick={() => approveMany()} data-testid="approve-all">
              <CheckCircle2 /> Approve all ({q.data?.total ?? items.length})
            </Button>
          </div>
        )}
      </div>
      {!items.length ? (
        <EmptyState icon={CheckCircle2} title="Nothing to review" description="New prospects show up here after launch." />
      ) : (
        <div className="space-y-3" data-testid="approvals">
          {items.map((e) => (
            <Card key={e.id} className="p-4" data-testid="approval-card">
              <div className="flex items-start gap-3">
                {write && e.status === 'pending_approval' && (
                  <Checkbox
                    aria-label={`Select ${e.email}`}
                    className="mt-1"
                    checked={selected.includes(e.id)}
                    onChange={(ev) => setSelected((xs) => (ev.target.checked ? [...xs, e.id] : xs.filter((x) => x !== e.id)))}
                  />
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{e.name ?? e.email}</span>
                    <span className="text-xs text-muted-foreground">
                      {e.email}
                      {e.company ? ` · ${e.company.name}` : ''}
                    </span>
                    <Badge variant={ENROLLMENT_STATUS[e.status].variant}>{ENROLLMENT_STATUS[e.status].label}</Badge>
                  </div>
                  {e.attention && <div className="mt-1 text-xs text-warning-strong">{e.attention}</div>}
                  {e.preview && (
                    <div className="mt-2 rounded-md bg-muted/40 p-2 text-sm">
                      <div className="font-medium">{e.preview.subject}</div>
                      <div className="mt-1 line-clamp-4 whitespace-pre-wrap text-muted-foreground">{e.preview.body}</div>
                    </div>
                  )}
                </div>
                {write && (
                  <div className="flex shrink-0 flex-col gap-1.5">
                    {e.status === 'pending_approval' && (
                      <Button size="sm" disabled={busy} onClick={() => run(() => api.approve(e.id), () => 'Approved')} data-testid="approve-one">
                        Approve
                      </Button>
                    )}
                    <Button size="sm" variant="outline" onClick={() => setOpen(e.id)}>
                      Edit
                    </Button>
                    <Button size="sm" variant="ghost" disabled={busy} onClick={() => run(() => api.skip(e.id), () => 'Skipped')}>
                      Skip
                    </Button>
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}
      <EnrollmentSheet appId={appId} id={open} write={write} onClose={() => setOpen(null)} />
    </>
  )
}
