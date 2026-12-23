/** One booking page: details and rules, weekly hours and date overrides per host, questions, and the link / embed code. */
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { ExternalLink, Plus, Trash2, X } from 'lucide-react'
import { ApiError, errorMessage } from '@/api/client'
import { bkk, bookingApi, useBookingMeta, useBookingPage } from '@/api/booking'
import { ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Field, Input, Select, Textarea } from '@/components/ui/form-controls'
import { DatePicker, TimePicker } from '@/components/ui/date-picker'
import { Badge } from '@/components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { CodeBlock, ColorField, CopyButton, Section, Switch } from '@/modules/forms/ui'
import type { BookingMeta, BookingPage, BookingPageUpdate, BookingQuestions, DateOverride, TimeRange, WeeklyHours } from '@/types/booking'
import { productName } from '@/lib/brand'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const DURATIONS = [15, 20, 30, 45, 60, 90, 120]
type Draft = Required<Omit<BookingPageUpdate, 'slot_interval_minutes' | 'max_per_day' | 'description' | 'location_value' | 'confirmation_message' | 'price'>> &
  Pick<BookingPage, 'slot_interval_minutes' | 'max_per_day' | 'description' | 'location_value' | 'confirmation_message' | 'price'>

const MEETING_HINT: Record<'google_meet' | 'teams' | 'zoom', string> = {
  google_meet: "Each booking gets its own Google Meet link from the host's Google Calendar. Every host needs Google Calendar connected.",
  teams: "Each booking gets its own Teams link from the host's Outlook Calendar. Every host needs Outlook Calendar connected with a Microsoft 365 work or school account.",
  zoom: "Each booking gets its own Zoom meeting in the host's Zoom account. Every host needs Zoom connected.",
}

function toDraft(p: BookingPage): Draft {
  return {
    name: p.name,
    slug: p.slug,
    description: p.description,
    duration_minutes: p.duration_minutes,
    price: p.price,
    slot_interval_minutes: p.slot_interval_minutes,
    location_type: p.location_type,
    location_value: p.location_value,
    host_ids: p.host_ids,
    availability: p.availability,
    overrides: p.overrides,
    buffer_before_minutes: p.buffer_before_minutes,
    buffer_after_minutes: p.buffer_after_minutes,
    min_notice_minutes: p.min_notice_minutes,
    max_days_ahead: p.max_days_ahead,
    max_per_day: p.max_per_day,
    questions: p.questions,
    confirmation_message: p.confirmation_message,
    color: p.color,
    enabled: p.enabled,
  }
}

const num = (v: string, fallback: number) => (v.trim() === '' || Number.isNaN(Number(v)) ? fallback : Math.max(0, Math.round(Number(v))))

export function BookingPageEditor() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const { pageId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const q = useBookingPage(appId, pageId)
  const meta = useBookingMeta(appId)
  const write = can('bookings.write')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const page = q.data

  useEffect(() => {
    if (page) setDraft(toDraft(page))
  }, [page])
  const dirty = useMemo(() => !!page && !!draft && JSON.stringify(toDraft(page)) !== JSON.stringify(draft), [page, draft])
  const set = (patch: Partial<Draft>) => setDraft((d) => (d ? { ...d, ...patch } : d))

  const save = async () => {
    if (!draft) return
    setSaving(true)
    try {
      const p = await bookingApi(appId).update(pageId, draft)
      qc.setQueryData(bkk.page(appId, pageId), p)
      await qc.invalidateQueries({ queryKey: bkk.pages(appId) })
      toast.success('Saved')
    } catch (e) {
      if (!(e instanceof ApiError && e.code === 'PLAN_FEATURE')) toast.error(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }
  const remove = async () => {
    try {
      await bookingApi(appId).remove(pageId)
      await qc.invalidateQueries({ queryKey: bkk.all(appId) })
      navigate(`/apps/${appId}/bookings?tab=pages`)
    } catch (e) {
      toast.error(errorMessage(e))
      setDeleting(false)
    }
  }

  if (q.isLoading || (!draft && !q.isError)) return <LoadingRows />
  if (q.isError || !page || !draft) return <ErrorState error={q.error} onRetry={() => q.refetch()} />

  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: org?.name ?? '' },
          { label: app!.name, to: `/apps/${appId}` },
          { label: 'Bookings', to: `/apps/${appId}/bookings?tab=pages` },
          { label: page.name },
        ]}
        title={page.name}
        description={`Times are in ${page.timezone.replace(/_/g, ' ')} (the application's time zone). Visitors see them in their own.`}
        actions={
          <>
            <Badge variant={page.enabled ? 'success' : 'secondary'}>{page.enabled ? 'Taking bookings' : 'Off'}</Badge>
            <CopyButton text={page.embed.hosted_url} label="Copy link" testId="copy-booking-link" />
            <Button asChild variant="outline" size="sm">
              <a href={page.embed.hosted_url} target="_blank" rel="noopener noreferrer">
                <ExternalLink /> Preview
              </a>
            </Button>
            {write && (
              <Button onClick={save} loading={saving} disabled={!dirty} data-testid="save-booking-page">
                Save
              </Button>
            )}
          </>
        }
      />
      <fieldset disabled={!write} className="min-w-0">
        <Tabs defaultValue="details">
          <TabsList>
            <TabsTrigger value="details">Details</TabsTrigger>
            <TabsTrigger value="availability">Availability</TabsTrigger>
            <TabsTrigger value="questions">Questions</TabsTrigger>
            <TabsTrigger value="share">Share</TabsTrigger>
          </TabsList>
          <TabsContent value="details" className="mt-4 space-y-4">
            <DetailsTab draft={draft} set={set} meta={meta.data} />
          </TabsContent>
          <TabsContent value="availability" className="mt-4 space-y-4">
            <AvailabilityTab draft={draft} set={set} meta={meta.data} />
          </TabsContent>
          <TabsContent value="questions" className="mt-4 space-y-4">
            <QuestionsTab questions={draft.questions} onChange={(questions) => set({ questions })} message={draft.confirmation_message} onMessage={(m) => set({ confirmation_message: m })} />
          </TabsContent>
          <TabsContent value="share" className="mt-4 space-y-4">
            <ShareTab page={page} />
          </TabsContent>
        </Tabs>
        {write && (
          <div className="mt-6 flex justify-between">
            <Button variant="ghost" className="text-danger-strong" onClick={() => setDeleting(true)}>
              <Trash2 /> Delete page
            </Button>
            <Button onClick={save} loading={saving} disabled={!dirty}>
              Save changes
            </Button>
          </div>
        )}
      </fieldset>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete this booking page?"
        description="The link stops working. Past bookings stay on the contacts' timelines. Pages with upcoming bookings can't be deleted: turn them off instead."
        confirmLabel="Delete"
        destructive
        onConfirm={remove}
      />
    </>
  )
}

// ------------------------------------------------------------------ details

function DetailsTab({ draft, set, meta }: { draft: Draft; set: (p: Partial<Draft>) => void; meta?: BookingMeta }) {
  const toggleHost = (id: string, on: boolean) => {
    const ids = on ? [...draft.host_ids, id] : draft.host_ids.filter((h) => h !== id)
    if (ids.length) set({ host_ids: ids })
  }
  return (
    <>
      <Section title="Page">
        <Switch id="bp-enabled" checked={draft.enabled} onChange={(enabled) => set({ enabled })} label="Taking bookings" hint="Turn off to hide the page without deleting it." />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" htmlFor="bp-name">
            <Input id="bp-name" value={draft.name} maxLength={120} onChange={(e) => set({ name: e.target.value })} />
          </Field>
          <Field label="Link" htmlFor="bp-slug" hint={meta ? `${meta.booking_url_base}${draft.slug}` : undefined}>
            <Input id="bp-slug" value={draft.slug} maxLength={60} onChange={(e) => set({ slug: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-') })} />
          </Field>
        </div>
        <Field label="Description" htmlFor="bp-desc" hint="What the appointment is for and anything to bring.">
          <Textarea id="bp-desc" rows={3} maxLength={2000} value={draft.description ?? ''} onChange={(e) => set({ description: e.target.value })} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Duration" htmlFor="bp-dur">
            <Select id="bp-dur" value={draft.duration_minutes} onChange={(e) => set({ duration_minutes: Number(e.target.value) })}>
              {[...new Set([...DURATIONS, draft.duration_minutes])].sort((a, b) => a - b).map((d) => (
                <option key={d} value={d}>{d} minutes</option>
              ))}
            </Select>
          </Field>
          <Field label="Location" htmlFor="bp-loc">
            <Select id="bp-loc" value={draft.location_type} onChange={(e) => set({ location_type: e.target.value as Draft['location_type'] })}>
              <option value="phone">Phone call</option>
              <option value="orbit_meet">Video call: {productName()} Meet (free)</option>
              <option value="video">Video call</option>
              <option value="in_person">In person</option>
              {(meta?.meeting_providers?.google_meet || draft.location_type === 'google_meet') && <option value="google_meet">Google Meet (link per booking)</option>}
              {(meta?.meeting_providers?.teams || draft.location_type === 'teams') && <option value="teams">Microsoft Teams (link per booking)</option>}
              {(meta?.meeting_providers?.zoom || draft.location_type === 'zoom') && <option value="zoom">Zoom (meeting per booking)</option>}
            </Select>
          </Field>
          <ColorField id="bp-color" label="Colour" value={draft.color} onChange={(color) => set({ color })} />
        </div>
        {draft.location_type === 'orbit_meet' && (
          <p className="text-sm text-muted-foreground" data-testid="orbit-meet-hint">
            Each booking gets its own video room. The link is in the confirmation and reminder emails; guests join in their browser with nothing to install. If they don&apos;t
            show up, the booking is marked a no-show, you get a follow-up task and they get an email to book again.
          </p>
        )}
        {(draft.location_type === 'google_meet' || draft.location_type === 'teams' || draft.location_type === 'zoom') && (
          <p className="text-sm text-muted-foreground" data-testid="meet-hint">
            {MEETING_HINT[draft.location_type]} The link is emailed to the visitor and shown on their booking page.{' '}
            <Link to="/account#calendar" className="underline underline-offset-2">
              Connect on your Account page
            </Link>
            .
          </p>
        )}
        <Field label="Price (₹)" htmlFor="bp-price" hint="Leave empty for free bookings. Visitors get a UPI payment link after booking (your UPI ID in CRM settings > Quotes and payments); you confirm the payment on the booking. Paid bookings are part of Pro.">
          <Input
            id="bp-price"
            type="number"
            min={1}
            step="0.01"
            className="sm:max-w-48"
            value={draft.price ?? ''}
            onChange={(e) => set({ price: e.target.value ? Number(e.target.value) : null })}
            data-testid="booking-price"
          />
        </Field>
        {(draft.location_type === 'video' || draft.location_type === 'in_person') && (
          <Field label={draft.location_type === 'video' ? 'Video link' : 'Address'} htmlFor="bp-locv" hint={draft.location_type === 'video' ? 'Shared in the confirmation email, e.g. your Google Meet or Zoom link.' : 'Shown on the page and in the confirmation email.'}>
            <Input id="bp-locv" maxLength={500} value={draft.location_value ?? ''} onChange={(e) => set({ location_value: e.target.value })} />
          </Field>
        )}
      </Section>

      <Section
        title="Hosts"
        description={draft.host_ids.length > 1 ? 'Bookings rotate between the hosts who are free at the chosen time (round robin).' : 'Who takes these appointments. Add more hosts to share them in turn (Pro).'}
      >
        <ul className="space-y-2">
          {meta?.hosts.map((h) => {
            const on = draft.host_ids.includes(h.id)
            return (
              <li key={h.id} className="flex items-center gap-2">
                <input
                  id={`host-${h.id}`}
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={on}
                  disabled={on && draft.host_ids.length === 1}
                  onChange={(e) => toggleHost(h.id, e.target.checked)}
                />
                <label htmlFor={`host-${h.id}`} className="text-sm">
                  {h.full_name || h.email} <span className="text-muted-foreground">{h.full_name ? h.email : ''}</span>
                </label>
                {meta?.calendar_sync && h.calendar && <HostCalendarBadge status={h.calendar} provider={h.calendar_provider} />}
                {h.zoom && <Badge variant="success">Zoom connected</Badge>}
              </li>
            )
          })}
        </ul>
        {meta?.calendar_sync && (
          <p className="text-xs text-muted-foreground">
            Hosts with Google or Outlook Calendar connected aren&apos;t offered at times they&apos;re busy, and each booking is added to their calendar.
            Each host connects their own calendar on their{' '}
            <Link to="/account#calendar" className="underline underline-offset-2">
              Account page
            </Link>
            .
          </p>
        )}
        {meta && !meta.round_robin && draft.host_ids.length > 1 && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong">Round-robin booking across several hosts is part of Pro.</p>
        )}
      </Section>

      <Section title="Booking rules">
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Start times every" htmlFor="bp-int">
            <Select id="bp-int" value={draft.slot_interval_minutes ?? ''} onChange={(e) => set({ slot_interval_minutes: e.target.value ? Number(e.target.value) : null })}>
              <option value="">Length of the meeting</option>
              {[10, 15, 20, 30, 45, 60].map((m) => <option key={m} value={m}>{m} minutes</option>)}
            </Select>
          </Field>
          <Field label="Buffer before (minutes)" htmlFor="bp-bb">
            <Input id="bp-bb" type="number" min={0} max={240} value={draft.buffer_before_minutes} onChange={(e) => set({ buffer_before_minutes: num(e.target.value, 0) })} />
          </Field>
          <Field label="Buffer after (minutes)" htmlFor="bp-ba">
            <Input id="bp-ba" type="number" min={0} max={240} value={draft.buffer_after_minutes} onChange={(e) => set({ buffer_after_minutes: num(e.target.value, 0) })} />
          </Field>
          <Field label="Minimum notice (hours)" htmlFor="bp-notice">
            <Input id="bp-notice" type="number" min={0} max={720} step="0.5" value={draft.min_notice_minutes / 60} onChange={(e) => set({ min_notice_minutes: Math.round(Number(e.target.value || 0) * 60) })} />
          </Field>
          <Field label="Book up to (days ahead)" htmlFor="bp-ahead">
            <Input id="bp-ahead" type="number" min={1} max={365} value={draft.max_days_ahead} onChange={(e) => set({ max_days_ahead: Math.max(1, num(e.target.value, 30)) })} />
          </Field>
          <Field label="Max bookings a day" htmlFor="bp-max" hint="Leave empty for no limit.">
            <Input id="bp-max" type="number" min={1} max={200} value={draft.max_per_day ?? ''} onChange={(e) => set({ max_per_day: e.target.value ? Math.max(1, num(e.target.value, 1)) : null })} />
          </Field>
        </div>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ availability

function RangesEditor({ ranges, onChange, idPrefix }: { ranges: TimeRange[]; onChange: (r: TimeRange[]) => void; idPrefix: string }) {
  return (
    <div className="space-y-2">
      {ranges.map((r, i) => (
        <div key={i} className="flex items-center gap-2">
          <TimePicker aria-label="From" id={`${idPrefix}-s${i}`} className="w-32" value={r.start} onChange={(start) => onChange(ranges.map((x, j) => (j === i ? { ...x, start } : x)))} />
          <span className="text-muted-foreground">–</span>
          <TimePicker aria-label="To" className="w-32" value={r.end === '24:00' ? '23:59' : r.end} onChange={(end) => onChange(ranges.map((x, j) => (j === i ? { ...x, end } : x)))} />
          <Button variant="ghost" size="icon" aria-label="Remove time range" onClick={() => onChange(ranges.filter((_, j) => j !== i))}>
            <X />
          </Button>
        </div>
      ))}
      <Button variant="outline" size="sm" onClick={() => onChange([...ranges, ranges.length ? { start: '14:00', end: '17:00' } : { start: '09:00', end: '17:00' }])}>
        <Plus /> Add hours
      </Button>
    </div>
  )
}

function AvailabilityTab({ draft, set, meta }: { draft: Draft; set: (p: Partial<Draft>) => void; meta?: BookingMeta }) {
  const [hostId, setHostId] = useState(draft.host_ids[0])
  const host = draft.host_ids.includes(hostId) ? hostId : draft.host_ids[0]!
  const name = (id: string | null) => {
    const h = meta?.hosts.find((x) => x.id === id)
    return h ? h.full_name || h.email : 'Unknown'
  }
  const week: WeeklyHours = draft.availability[host] ?? {}
  const setDay = (d: number, ranges: TimeRange[]) => set({ availability: { ...draft.availability, [host]: { ...week, [String(d)]: ranges } } })
  const copyToAll = () => {
    const first = DAYS.map((_, d) => week[String(d)] ?? []).find((r) => r.length) ?? []
    set({ availability: { ...draft.availability, [host]: Object.fromEntries(DAYS.map((_, d) => [String(d), d < 5 ? first : week[String(d)] ?? []])) } })
  }
  const setOverride = (i: number, patch: Partial<DateOverride>) => set({ overrides: draft.overrides.map((o, j) => (j === i ? { ...o, ...patch } : o)) })
  const addOverride = () => {
    const d = new Date()
    d.setDate(d.getDate() + 7)
    set({ overrides: [...draft.overrides, { date: d.toISOString().slice(0, 10), host_id: null, ranges: [], label: '' }] })
  }

  return (
    <>
      <Section title="Weekly hours" description={`When ${draft.host_ids.length > 1 ? 'each host' : 'you'} can take bookings, in ${meta?.timezone.replace(/_/g, ' ') ?? 'the application time zone'}.`}>
        {draft.host_ids.length > 1 && (
          <Field label="Host" htmlFor="av-host" className="max-w-xs">
            <Select id="av-host" value={host} onChange={(e) => setHostId(e.target.value)}>
              {draft.host_ids.map((h) => <option key={h} value={h}>{name(h)}</option>)}
            </Select>
          </Field>
        )}
        <ul className="divide-y rounded-md border">
          {DAYS.map((label, d) => {
            const ranges = week[String(d)] ?? []
            return (
              <li key={label} className="flex flex-wrap items-start gap-4 p-3" data-testid={`day-${d}`}>
                <label className="flex w-36 items-center gap-2 pt-1.5 text-sm font-medium">
                  <input type="checkbox" className="size-4 accent-primary" checked={ranges.length > 0} onChange={(e) => setDay(d, e.target.checked ? [{ start: '09:00', end: '17:00' }] : [])} />
                  {label}
                </label>
                {ranges.length ? <RangesEditor idPrefix={`d${d}`} ranges={ranges} onChange={(r) => setDay(d, r)} /> : <span className="pt-1.5 text-sm text-muted-foreground">Unavailable</span>}
              </li>
            )
          })}
        </ul>
        <Button variant="outline" size="sm" onClick={copyToAll}>Copy the first open day to Monday–Friday</Button>
      </Section>

      <Section title="Date overrides" description="Holidays, days off or special hours on a date. An override with no hours closes that day.">
        {draft.overrides.length === 0 && <p className="text-sm text-muted-foreground">No overrides.</p>}
        <ul className="space-y-3">
          {draft.overrides.map((o, i) => (
            <li key={i} className="flex flex-wrap items-start gap-3 rounded-md border p-3" data-testid="override-row">
              <DatePicker aria-label="Date" className="w-40" value={o.date} onChange={(date) => setOverride(i, { date })} />
              <Select aria-label="Applies to" className="w-44" value={o.host_id ?? ''} onChange={(e) => setOverride(i, { host_id: e.target.value || null })}>
                <option value="">Every host</option>
                {draft.host_ids.map((h) => <option key={h} value={h}>{name(h)}</option>)}
              </Select>
              <Input aria-label="Label" placeholder="Label, e.g. Diwali" className="w-44" maxLength={80} value={o.label ?? ''} onChange={(e) => setOverride(i, { label: e.target.value })} />
              <div className="min-w-[16rem] flex-1">
                {o.ranges.length === 0 ? (
                  <div className="flex items-center gap-2 pt-1.5 text-sm">
                    <Badge variant="secondary">Closed</Badge>
                    <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setOverride(i, { ranges: [{ start: '10:00', end: '13:00' }] })}>Set special hours instead</Button>
                  </div>
                ) : (
                  <RangesEditor idPrefix={`o${i}`} ranges={o.ranges} onChange={(ranges) => setOverride(i, { ranges })} />
                )}
              </div>
              <Button variant="ghost" size="icon" aria-label="Remove override" onClick={() => set({ overrides: draft.overrides.filter((_, j) => j !== i) })}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
        <Button variant="outline" size="sm" onClick={addOverride} data-testid="add-override">
          <Plus /> Add a date
        </Button>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ questions

function QuestionsTab({ questions, onChange, message, onMessage }: { questions: BookingQuestions; onChange: (q: BookingQuestions) => void; message: string | null; onMessage: (m: string) => void }) {
  const custom = questions.custom
  const setQ = (i: number, patch: Partial<BookingQuestions['custom'][number]>) => onChange({ ...questions, custom: custom.map((c, j) => (j === i ? { ...c, ...patch } : c)) })
  return (
    <>
      <Section title="Questions" description="Name is always asked. Ask for an email or a phone number (or both) as required so the booking reaches a contact.">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Email" htmlFor="q-email">
            <Select id="q-email" value={questions.email} onChange={(e) => onChange({ ...questions, email: e.target.value as BookingQuestions['email'] })}>
              <option value="required">Required</option>
              <option value="optional">Optional</option>
            </Select>
          </Field>
          <Field label="Phone" htmlFor="q-phone">
            <Select id="q-phone" value={questions.phone} onChange={(e) => onChange({ ...questions, phone: e.target.value as BookingQuestions['phone'] })}>
              <option value="required">Required</option>
              <option value="optional">Optional</option>
              <option value="hidden">Don't ask</option>
            </Select>
          </Field>
        </div>
        {questions.email !== 'required' && questions.phone !== 'required' && (
          <p className="text-sm text-danger-strong" role="alert">Make the email or the phone number required.</p>
        )}
        <ul className="space-y-3">
          {custom.map((c, i) => (
            <li key={c.id ?? i} className="space-y-3 rounded-md border p-3" data-testid="custom-question">
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Question" htmlFor={`cq-${i}`} className="min-w-[14rem] flex-1">
                  <Input id={`cq-${i}`} maxLength={200} value={c.label} onChange={(e) => setQ(i, { label: e.target.value })} />
                </Field>
                <Field label="Answer" htmlFor={`cqt-${i}`} className="w-40">
                  <Select id={`cqt-${i}`} value={c.type} onChange={(e) => setQ(i, { type: e.target.value as 'text' | 'textarea' | 'select' })}>
                    <option value="text">Short text</option>
                    <option value="textarea">Long text</option>
                    <option value="select">Choice</option>
                  </Select>
                </Field>
                <label className="flex items-center gap-2 pb-2 text-sm">
                  <input type="checkbox" className="size-4 accent-primary" checked={c.required} onChange={(e) => setQ(i, { required: e.target.checked })} /> Required
                </label>
                <Button variant="ghost" size="icon" aria-label="Remove question" onClick={() => onChange({ ...questions, custom: custom.filter((_, j) => j !== i) })}>
                  <Trash2 />
                </Button>
              </div>
              {c.type === 'select' && (
                <Field label="Choices (one per line)" htmlFor={`cqo-${i}`}>
                  <Textarea id={`cqo-${i}`} rows={3} value={c.options.join('\n')} onChange={(e) => setQ(i, { options: e.target.value.split('\n') })} />
                </Field>
              )}
            </li>
          ))}
        </ul>
        {custom.length < 5 && (
          <Button variant="outline" size="sm" onClick={() => onChange({ ...questions, custom: [...custom, { label: '', type: 'text', required: false, options: [] }] })} data-testid="add-question">
            <Plus /> Add a question
          </Button>
        )}
        <p className="text-xs text-muted-foreground">Up to 5 extra questions. Answers are saved on the booking and in the host's task.</p>
      </Section>
      <Section title="Marketing consent" description="Optional. An unticked checkbox asking to email this person offers. Ticking it is recorded in the consent ledger with the wording below; your privacy notice (Settings → Privacy) is shown on the page.">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" className="size-4 accent-primary" data-testid="booking-marketing-consent"
            checked={!!questions.marketing_consent?.enabled}
            onChange={(e) => onChange({ ...questions, marketing_consent: { text: questions.marketing_consent?.text || 'Email me news and offers. I can unsubscribe at any time.', enabled: e.target.checked } })} />
          Ask for consent to marketing emails
        </label>
        {questions.marketing_consent?.enabled && (
          <Field label="Checkbox text" htmlFor="q-consent-text">
            <Input id="q-consent-text" maxLength={300} value={questions.marketing_consent.text}
              onChange={(e) => onChange({ ...questions, marketing_consent: { enabled: true, text: e.target.value } })} />
          </Field>
        )}
      </Section>
      <Section title="Confirmation" description="Shown after booking and in the confirmation email.">
        <Textarea aria-label="Confirmation message" rows={3} maxLength={2000} value={message ?? ''} onChange={(e) => onMessage(e.target.value)} />
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ share

function ShareTab({ page }: { page: BookingPage }) {
  return (
    <>
      <Section title="Link" description="Share it on WhatsApp, in emails, on your Google Business profile or in ads.">
        <div className="flex flex-wrap items-center gap-2">
          <code className="min-w-0 break-all rounded-md border bg-muted/50 px-3 py-2 text-sm">{page.embed.hosted_url}</code>
          <CopyButton text={page.embed.hosted_url} label="Copy link" />
        </div>
        {page.branding && <p className="text-xs text-muted-foreground">Starter pages show “Powered by Lead Orbit”. Upgrade to Pro to remove it.</p>}
      </Section>
      <Section title="Embed on your website" description="Show the calendar inside a page, or open it in a pop-up from a button.">
        <p className="text-sm font-medium">Inline</p>
        <CodeBlock code={page.embed.inline} testId="embed-inline" />
        <p className="text-sm font-medium">Pop-up button</p>
        <CodeBlock code={page.embed.popup} testId="embed-popup" />
      </Section>
      <Section title="Preview">
        <iframe title="Booking page preview" src={`${page.embed.iframe_url}`} className="h-[640px] w-full rounded-md border bg-white" />
        <p className="text-xs text-muted-foreground">Save to see your changes here. Bookings you make in the preview are real.</p>
      </Section>
    </>
  )
}

/** A host's calendar connection (Google or Outlook), as shown next to them in the Hosts list. */
function HostCalendarBadge({ status, provider }: { status: 'connected' | 'revoked' | 'not_connected'; provider?: string | null }) {
  if (status === 'connected') return <Badge variant="success">{provider === 'microsoft' ? 'Outlook' : provider === 'google' ? 'Google' : 'Calendar'} connected</Badge>
  if (status === 'revoked') return <Badge variant="warning">Calendar needs reconnecting</Badge>
  return <Badge variant="secondary">No calendar</Badge>
}
