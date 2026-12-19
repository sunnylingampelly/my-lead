/** Lead Orbit Meet pages: the public room guests open from their booking email (/m/:token), the host's room in the
 * app (/apps/:appId/meetings/:id/room) and the meetings list (/apps/:appId/meetings). */
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Settings, Video } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { meetingKeys, meetingsApi, publicMeetApi, useMeetings, type Meeting, type MeetSettings } from '@/api/meetings'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatMoney } from '@/lib/money'
import { formatDateTime } from '@/lib/utils'
import { CopyButton } from '@/modules/forms/ui'
import { OneOffEmailDialog } from '@/modules/crm/OneOffEmailDialog'
import { MeetingRoom } from './MeetingRoom'
import { productName } from '@/lib/brand'

const when = (iso: string | null) =>
  iso ? new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit' }).format(new Date(iso)) : ''

const resumeKey = (token: string) => `lo-meet:${token}`

/** /m/:token — guests join without an account. */
export function PublicMeetPage() {
  const { token = '' } = useParams()
  const info = useQuery({ queryKey: ['public-meet', token], queryFn: () => publicMeetApi.info(token), retry: false })
  if (info.isLoading) return <div className="grid min-h-dvh place-items-center text-sm text-muted-foreground">Loading…</div>
  if (info.isError || !info.data)
    return (
      <div className="grid min-h-dvh place-items-center p-6 text-center">
        <div>
          <h1 className="text-xl font-semibold">This meeting link isn&apos;t valid</h1>
          <p className="mt-1 text-sm text-muted-foreground">Check the link in your email.</p>
        </div>
      </div>
    )
  const m = info.data
  if (m.closed)
    return (
      <div className="grid min-h-dvh place-items-center p-6 text-center">
        <div>
          <h1 className="text-xl font-semibold">{m.closed === 'cancelled' ? 'This meeting was cancelled' : 'This meeting is over'}</h1>
          {m.booking_page_url && (
            <Button asChild className="mt-4">
              <a href={m.booking_page_url}>Book a new time</a>
            </Button>
          )}
        </div>
      </div>
    )
  return (
    <MeetingRoom
      title={m.title}
      subtitle={[m.host_name ? `with ${m.host_name}` : null, when(m.scheduled_start)].filter(Boolean).join(' · ')}
      business={m.business}
      registration={m.registration}
      defaultName={m.guest_name ?? ''}
      askName
      join={async (name) => {
        const out = await publicMeetApi.join(token, name, localStorage.getItem(resumeKey(token)))
        localStorage.setItem(resumeKey(token), out.token)
        return out
      }}
    />
  )
}

/** /apps/:appId/meetings/:id/room — the host joins from the app. */
export function HostRoomPage() {
  const { app, can } = useWorkspace()
  const qc = useQueryClient()
  const { meetingId = '' } = useParams()
  const appId = app!.id
  const q = useQuery({ queryKey: meetingKeys.one(appId, meetingId), queryFn: () => meetingsApi(appId).get(meetingId) })
  if (q.isLoading) return <LoadingRows rows={3} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const m = q.data
  // Full screen over the app (a portal, so the app layout's containers don't clip it).
  return createPortal(
    <div className="fixed inset-0 z-[60] overflow-auto bg-background">
      <MeetingRoom
        title={m.title}
        subtitle={m.scheduled_start ? when(m.scheduled_start) : undefined}
        defaultName=""
        askName={false}
        canRecord
        onEndForEveryone={
          can('bookings.write')
            ? async () => {
                await meetingsApi(appId).end(m.id)
                await qc.invalidateQueries({ queryKey: ['meetings', appId] })
              }
            : undefined
        }
        endedNote={
          <Button asChild variant="outline" className="mt-4">
            <Link to={`/apps/${appId}/meetings/${m.id}`}>Back to the meeting</Link>
          </Button>
        }
        join={async () => {
          const key = resumeKey(`host:${m.id}`)
          const out = await meetingsApi(appId).join(m.id, sessionStorage.getItem(key))
          sessionStorage.setItem(key, out.token)
          return out
        }}
      />
    </div>,
    document.body,
  )
}

const STATUS: Record<Meeting['status'], [string, 'success' | 'secondary' | 'warning' | 'default']> = {
  scheduled: ['Scheduled', 'default'],
  live: ['Live', 'success'],
  ended: ['Ended', 'secondary'],
  cancelled: ['Cancelled', 'secondary'],
}

/** /apps/:appId/meetings */
export function MeetingsPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const [creating, setCreating] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Meetings' }]}
        title="Meetings"
        description={`Free video calls in the browser. Booking pages set to ${productName()} Meet get a room for every booking; you can also start one now and share the link.`}
        actions={
          <>
            <Button variant="outline" onClick={() => setSettingsOpen(true)} data-testid="meet-settings">
              <Settings /> Settings
            </Button>
            {can('bookings.write') && (
              <Button onClick={() => setCreating(true)} data-testid="meeting-new">
                <Video /> Start a meeting
              </Button>
            )}
          </>
        }
      />
      <Tabs defaultValue="upcoming">
        <TabsList>
          <TabsTrigger value="upcoming">Upcoming</TabsTrigger>
          <TabsTrigger value="past">Past</TabsTrigger>
        </TabsList>
        <TabsContent value="upcoming">
          <MeetingsTable appId={appId} when="upcoming" />
        </TabsContent>
        <TabsContent value="past">
          <MeetingsTable appId={appId} when="past" />
          <RelayCard appId={appId} />
        </TabsContent>
      </Tabs>
      {creating && <NewMeetingDialog appId={appId} onClose={() => setCreating(false)} />}
      {settingsOpen && <MeetSettingsDialog appId={appId} editable={can('settings.write')} onClose={() => setSettingsOpen(false)} />}
    </>
  )
}

function MeetingsTable({ appId, when: w }: { appId: string; when: 'upcoming' | 'past' }) {
  const q = useMeetings(appId, w)
  if (q.isLoading) return <LoadingRows rows={4} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!q.data?.length)
    return <EmptyState icon={Video} title={w === 'upcoming' ? 'No upcoming meetings' : 'No past meetings yet'} description={`Set a booking page's location to ${productName()} Meet, or start a meeting now.`} />
  return (
    <Card>
      <Table>
        <THead>
          <TR>
            <TH>Meeting</TH>
            <TH>When</TH>
            <TH>Status</TH>
            <TH>{w === 'past' ? 'Attendance' : 'Link'}</TH>
            <TH />
          </TR>
        </THead>
        <TBody>
          {q.data.map((m) => (
            <TR key={m.id}>
              <TD>
                <Link to={`/apps/${appId}/meetings/${m.id}`} className="font-medium hover:underline">
                  {m.title}
                </Link>
                <div className="text-xs text-muted-foreground">{m.host?.name}</div>
              </TD>
              <TD className="whitespace-nowrap text-sm">{m.scheduled_start ? formatDateTime(m.scheduled_start) : '—'}</TD>
              <TD>
                <Badge variant={STATUS[m.status][1]}>{STATUS[m.status][0]}</Badge>
                {m.notes_status === 'ready' && (
                  <Badge variant="success" className="ml-1">
                    Notes
                  </Badge>
                )}
                {m.no_show === 'guest' && (
                  <Badge variant="warning" className="ml-1">
                    No-show
                  </Badge>
                )}
              </TD>
              <TD className="text-sm">
                {w === 'past' ? (
                  m.together_seconds ? `${Math.max(1, Math.round(m.together_seconds / 60))} min together` : m.guest_joined_at ? 'Guest joined' : 'Guest didn’t join'
                ) : (
                  <CopyButton text={m.url} label="Copy link" />
                )}
              </TD>
              <TD className="text-right">
                {(m.status === 'scheduled' || m.status === 'live') && (
                  <Button asChild size="sm">
                    <Link to={`/apps/${appId}/meetings/${m.id}/room`}>Join</Link>
                  </Button>
                )}
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </Card>
  )
}

/** How calls connected: the share needing the relay is what Lead Orbit pays for. */
function RelayCard({ appId }: { appId: string }) {
  const q = useQuery({ queryKey: meetingKeys.relay(appId), queryFn: () => meetingsApi(appId).relayStats() })
  if (!q.data || !q.data.connections) return null
  const s = q.data
  return (
    <p className="mt-3 text-xs text-muted-foreground" data-testid="relay-stats">
      Last {s.days} days: {s.connections} connections, {s.relayed} through the relay ({Math.round((s.relay_rate ?? 0) * 100)}%).{' '}
      {Object.entries(s.by_network)
        .map(([k, v]) => `${k}: ${v.relayed}/${v.connections}`)
        .join(' · ')}
    </p>
  )
}

function MeetSettingsDialog({ appId, editable, onClose }: { appId: string; editable: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: meetingKeys.settings(appId), queryFn: () => meetingsApi(appId).settings() })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Meeting settings</DialogTitle>
          <DialogDescription>Recording and what guests see in the room.</DialogDescription>
        </DialogHeader>
        {q.isLoading ? (
          <LoadingRows rows={2} />
        ) : q.isError || !q.data ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : (
          <MeetSettingsForm
            s={q.data}
            editable={editable}
            onSaved={(s) => {
              qc.setQueryData(meetingKeys.settings(appId), s)
              onClose()
            }}
            save={(body) => meetingsApi(appId).updateSettings(body)}
            onCancel={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function MeetSettingsForm({
  s,
  editable,
  save,
  onSaved,
  onCancel,
}: {
  s: MeetSettings
  editable: boolean
  save: (body: { recording?: boolean; registration?: string }) => Promise<MeetSettings>
  onSaved: (s: MeetSettings) => void
  onCancel: () => void
}) {
  const { org } = useWorkspace()
  const [recording, setRecording] = useState(s.recording)
  const [registration, setRegistration] = useState(s.registration ?? '')
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    try {
      const out = await save({ ...(s.recording_locked || s.recording_needs_pro ? {} : { recording }), registration })
      toast.success('Meeting settings saved')
      onSaved(out)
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
        void submit()
      }}
    >
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5 size-4 accent-primary"
          checked={recording}
          onChange={(e) => setRecording(e.target.checked)}
          disabled={!editable || s.recording_locked || s.recording_needs_pro}
          data-testid="meet-setting-recording"
        />
        <span>
          <span className="font-medium">Allow recording for AI notes</span>
          <span className="block text-muted-foreground">
            {s.recording_needs_pro && !s.recording_locked ? (
              <>
                Recording with AI notes, action items and deal updates is part of Pro.{' '}
                {org && (
                  <Link to={`/orgs/${org.id}/billing#plan`} className="font-medium text-primary underline">
                    Upgrade to Pro
                  </Link>
                )}
              </>
            ) : s.recording_locked
              ? 'Turned off for US clinics: recordings of patient calls are health information, which needs a HIPAA agreement we can’t offer yet.'
              : 'The host can record the audio of a call once everyone in it agrees. After the call, AI writes the notes, charged from your wallet.'}
          </span>
        </span>
      </label>
      {s.draft_notes && !s.recording_locked && (
        <p className="rounded-md bg-muted p-3 text-xs text-muted-foreground">
          As a clinic, your AI notes are marked as a draft for the doctor to review. The AI only writes down what was said: it never suggests a diagnosis or medicine.
        </p>
      )}
      <Field
        label={s.clinic ? 'Doctor’s registration, shown to patients' : 'A line shown to guests (optional)'}
        htmlFor="meet-registration"
        hint={s.clinic ? 'Like: Dr. Asha Rao · Karnataka Medical Council Reg. No. 54321 (required for telemedicine in India)' : 'Like a licence or registration number'}
      >
        <Input id="meet-registration" maxLength={160} value={registration} onChange={(e) => setRegistration(e.target.value)} disabled={!editable} />
      </Field>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          {editable ? 'Cancel' : 'Close'}
        </Button>
        {editable && (
          <Button type="submit" loading={busy} data-testid="meet-settings-save">
            Save
          </Button>
        )}
      </DialogFooter>
    </form>
  )
}

function NewMeetingDialog({ appId, onClose }: { appId: string; onClose: () => void }) {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [minutes, setMinutes] = useState(30)
  const [busy, setBusy] = useState(false)
  const [made, setMade] = useState<Meeting | null>(null)
  const save = async () => {
    setBusy(true)
    try {
      const m = await meetingsApi(appId).create({ title: title.trim() || 'Meeting', minutes })
      await qc.invalidateQueries({ queryKey: ['meetings', appId] })
      setMade(m)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{made ? 'Your meeting is ready' : 'Start a meeting'}</DialogTitle>
          <DialogDescription>{made ? 'Send this link to the person you’re meeting. They join in their browser.' : 'A free 1:1 video call with a link to share.'}</DialogDescription>
        </DialogHeader>
        {made ? (
          <div className="grid gap-3">
            <div className="flex gap-2">
              <Input readOnly value={made.url} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
              <CopyButton text={made.url} label="Copy" />
            </div>
          </div>
        ) : (
          <div className="grid gap-4">
            <Field label="Title" htmlFor="mt-title">
              <Input id="mt-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder="Product demo" />
            </Field>
            <Field label="Length" htmlFor="mt-min">
              <Select id="mt-min" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
                {[15, 30, 45, 60, 90].map((n) => (
                  <option key={n} value={n}>
                    {n} minutes
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        )}
        <DialogFooter>
          {made ? (
            <Button asChild>
              <Link to={`/apps/${appId}/meetings/${made.id}/room`}>Join now</Link>
            </Button>
          ) : (
            <Button onClick={() => void save()} loading={busy} data-testid="meeting-create">
              Create
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const NOTES_STATUS: Record<Meeting['notes_status'], string> = {
  none: '',
  queued: 'Making the notes…',
  processing: 'Making the notes…',
  ready: '',
  failed: "The notes couldn't be made.",
  no_credit: 'Add money to your wallet to make the notes.',
}

const clock = (ms: number) => `${String(Math.floor(ms / 60000)).padStart(2, '0')}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}`

/** /apps/:appId/meetings/:meetingId — attendance, AI notes (approve action items into tasks), follow-up email, transcript. */
export function MeetingDetailPage() {
  const { app, org, can } = useWorkspace()
  const appId = app!.id
  const { meetingId = '' } = useParams()
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: meetingKeys.one(appId, meetingId),
    queryFn: () => meetingsApi(appId).get(meetingId),
    refetchInterval: (query) => (['queued', 'processing'].includes(query.state.data?.notes_status ?? '') ? 4000 : false),
  })
  const [busy, setBusy] = useState(false)
  const [emailOpen, setEmailOpen] = useState(false)
  if (q.isLoading) return <LoadingRows rows={4} />
  if (q.isError || !q.data) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  const m = q.data
  const refresh = () => qc.invalidateQueries({ queryKey: meetingKeys.one(appId, meetingId) })
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await fn()
      await refresh()
      toast.success(done)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const n = m.notes
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Meetings', to: `/apps/${appId}/meetings` }, { label: m.title }]}
        title={m.title}
        description={[m.scheduled_start ? formatDateTime(m.scheduled_start) : null, m.host?.name, m.guest_name].filter(Boolean).join(' · ')}
        actions={
          (m.status === 'scheduled' || m.status === 'live') && (
            <Button asChild>
              <Link to={`/apps/${appId}/meetings/${m.id}/room`}>Join</Link>
            </Button>
          )
        }
      />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="space-y-4 p-5 lg:col-span-2" data-testid="meeting-notes">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">Meeting notes</h2>
            {n?.simulated && <Badge variant="secondary">Simulated</Badge>}
            {m.notes_draft && m.notes_status === 'ready' && (
              <Badge variant="warning" data-testid="meeting-notes-draft">
                Draft for doctor review
              </Badge>
            )}
            {m.notes_charge && (
              <span className="text-xs text-muted-foreground">
                {m.notes_charge.currency} {m.notes_charge.amount.toFixed(2)} from your wallet
              </span>
            )}
          </div>
          {m.notes_status !== 'ready' ? (
            <div className="space-y-3 text-sm text-muted-foreground">
              {m.recorded ? (
                <>
                  <p>{NOTES_STATUS[m.notes_status] || 'This meeting was recorded. Make the notes when the call has ended.'}</p>
                  {m.notes_error && <p className="text-xs">{m.notes_error}</p>}
                  {can('bookings.write') && !['queued', 'processing'].includes(m.notes_status) && m.status !== 'live' && !m.recording_deleted_at && (
                    <Button size="sm" loading={busy} onClick={() => void act(() => meetingsApi(appId).makeNotes(m.id), 'Making the notes')}>
                      {m.notes_status === 'none' ? 'Make AI notes' : 'Try again'}
                    </Button>
                  )}
                </>
              ) : (
                <p>Not recorded. In a call, the host can click Record: once everyone agrees, the audio is turned into notes after the call.</p>
              )}
            </div>
          ) : (
            n && (
              <div className="space-y-4 text-sm">
                <p className="whitespace-pre-line">{m.summary}</p>
                {n.key_points.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-medium">Key points</h3>
                    <ul className="list-disc space-y-0.5 pl-5">
                      {n.key_points.map((k, i) => (
                        <li key={i}>{k}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {n.action_items.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-medium">Action items</h3>
                    <ul className="divide-y rounded-md border">
                      {n.action_items.map((a, i) => (
                        <li key={i} className="flex flex-wrap items-center gap-2 px-3 py-2">
                          <span className="flex-1">
                            {a.title} <span className="text-xs text-muted-foreground">· {a.owner === 'host' ? 'you' : 'them'}, in {a.due_in_days} days</span>
                          </span>
                          {a.task_id ? (
                            <Badge variant="success">Task created</Badge>
                          ) : (
                            can('crm.write') && (
                              <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => meetingsApi(appId).actionTask(m.id, i), 'Task created')}>
                                Create task
                              </Button>
                            )
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {n.next_step && (
                  <p>
                    <span className="font-medium">Next step:</span> {n.next_step}
                  </p>
                )}
                {n.follow_up_email.body && (
                  <div className="rounded-md border p-3">
                    <div className="mb-1 flex items-center gap-2">
                      <h3 className="flex-1 font-medium">Follow-up email draft</h3>
                      <CopyButton text={`${n.follow_up_email.subject}\n\n${n.follow_up_email.body}`} label="Copy" />
                      {m.contact_id && can('crm.write') && (
                        <Button size="sm" onClick={() => setEmailOpen(true)}>
                          Send…
                        </Button>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground">{n.follow_up_email.subject}</p>
                    <p className="mt-2 whitespace-pre-line">{n.follow_up_email.body}</p>
                  </div>
                )}
              </div>
            )
          )}
        </Card>
        <div className="space-y-4">
          {m.contact_id && can('crm.read') && (
            <Card className="space-y-3 p-5 text-sm" data-testid="meeting-deal">
              <h2 className="font-semibold">Deal</h2>
              {m.deal ? (
                <Link to={`/apps/${appId}/crm/deals/${m.deal.id}`} className="block rounded-md border p-3 hover:bg-muted/50">
                  <span className="block font-medium">{m.deal.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {[
                      m.deal.status === 'open' ? m.deal.stage : m.deal.status === 'won' ? 'Won' : 'Lost',
                      formatMoney(m.deal.amount, m.deal.currency),
                      m.deal.expected_close_date ? `closes ${m.deal.expected_close_date}` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </Link>
              ) : (
                <p className="text-muted-foreground">No open deal for {m.guest_name ?? 'this contact'} yet.</p>
              )}
              {n?.crm && n.crm.suggestions.length > 0 && (
                <div className="space-y-2">
                  <h3 className="font-medium">Suggested from the call</h3>
                  {n.crm.reason && <p className="text-xs text-muted-foreground">“{n.crm.reason}”</p>}
                  <ul className="divide-y rounded-md border">
                    {n.crm.suggestions.map((s, i) => (
                      <li key={i} className="flex items-center gap-2 px-3 py-2">
                        <span className="flex-1">{s.label}</span>
                        {s.status === 'applied' ? (
                          <Badge variant="success">Done</Badge>
                        ) : (
                          m.deal?.status === 'open' &&
                          m.deal.id === n.crm?.deal_id &&
                          can('crm.write') && (
                            <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => meetingsApi(appId).applyCrmUpdate(m.id, i), 'Deal updated')}>
                              Apply
                            </Button>
                          )
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {!m.deal && can('crm.write') && m.status !== 'live' && (
                <Button size="sm" loading={busy} onClick={() => void act(() => meetingsApi(appId).createDeal(m.id), 'Deal created')}>
                  {n?.crm?.suggestions.some((s) => s.status === 'pending') ? 'Create deal with these details' : 'Create deal'}
                </Button>
              )}
            </Card>
          )}
          <Card className="space-y-3 p-5 text-sm">
            <h2 className="font-semibold">Attendance</h2>
            <p>{m.together_seconds ? `${Math.max(1, Math.round(m.together_seconds / 60))} minutes together` : m.no_show === 'guest' ? 'The guest didn’t join' : 'Not held yet'}</p>
            <ul className="space-y-1">
              {m.participants.map((p) => (
                <li key={p.id} className="text-xs text-muted-foreground">
                  {p.name} ({p.role}) · {Math.round(p.seconds / 60)} min{p.consent ? ` · recording: ${p.consent}` : ''}
                  {p.connection.type ? ` · ${p.connection.type === 'relay' ? 'via relay' : 'direct'}` : ''}
                </li>
              ))}
            </ul>
            {m.recording_deleted_at && <p className="text-xs text-muted-foreground">The audio was deleted; the notes and transcript stay.</p>}
          </Card>
        </div>
      </div>
      {m.transcript.length > 0 && (
        <Card className="mt-4 p-5 text-sm">
          <h2 className="mb-2 font-semibold">Transcript</h2>
          <div className="max-h-[480px] space-y-2 overflow-y-auto">
            {m.transcript.map((t, i) => (
              <p key={i}>
                <span className="font-mono text-xs text-muted-foreground">{clock(t.start_ms)}</span> <span className="font-medium">{t.speaker}:</span> {t.text}
              </p>
            ))}
          </div>
        </Card>
      )}
      {m.contact_id && n && (
        <OneOffEmailDialog
          appId={appId}
          contact={{ id: m.contact_id, name: m.guest_name ?? 'Guest' }}
          open={emailOpen}
          onOpenChange={setEmailOpen}
          initialSubject={n.follow_up_email.subject}
          initialBody={n.follow_up_email.body}
        />
      )}
    </>
  )
}
