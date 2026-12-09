/** Lead Orbit Meet pages: the public room guests open from their booking email (/m/:token), the host's room in the
 * app (/apps/:appId/meetings/:id/room) and the meetings list (/apps/:appId/meetings). */
import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Video } from 'lucide-react'
import { errorMessage } from '@/api/client'
import { meetingKeys, meetingsApi, publicMeetApi, useMeetings, type Meeting } from '@/api/meetings'
import { EmptyState, ErrorState, LoadingRows, PageHeader } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Field, Input, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Table, TBody, TD, TH, THead, TR } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/hooks/useWorkspace'
import { formatDateTime } from '@/lib/utils'
import { CopyButton } from '@/modules/forms/ui'
import { MeetingRoom } from './MeetingRoom'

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
      subtitle={[m.business, m.host_name ? `with ${m.host_name}` : null, when(m.scheduled_start)].filter(Boolean).join(' · ')}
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
  const { app } = useWorkspace()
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
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: org?.name ?? '' }, { label: app!.name, to: `/apps/${appId}` }, { label: 'Meetings' }]}
        title="Meetings"
        description="Free video calls in the browser. Booking pages set to Lead Orbit Meet get a room for every booking; you can also start one now and share the link."
        actions={
          can('forms.write') && (
            <Button onClick={() => setCreating(true)} data-testid="meeting-new">
              <Video /> Start a meeting
            </Button>
          )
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
    </>
  )
}

function MeetingsTable({ appId, when: w }: { appId: string; when: 'upcoming' | 'past' }) {
  const q = useMeetings(appId, w)
  if (q.isLoading) return <LoadingRows rows={4} />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!q.data?.length)
    return <EmptyState icon={Video} title={w === 'upcoming' ? 'No upcoming meetings' : 'No past meetings yet'} description="Set a booking page's location to Lead Orbit Meet, or start a meeting now." />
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
                <div className="font-medium">{m.title}</div>
                <div className="text-xs text-muted-foreground">{m.host?.name}</div>
              </TD>
              <TD className="whitespace-nowrap text-sm">{m.scheduled_start ? formatDateTime(m.scheduled_start) : '—'}</TD>
              <TD>
                <Badge variant={STATUS[m.status][1]}>{STATUS[m.status][0]}</Badge>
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
