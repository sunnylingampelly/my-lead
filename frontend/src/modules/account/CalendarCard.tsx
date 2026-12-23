import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { CalendarCheck, CalendarX, Video } from 'lucide-react'
import { calendarApi, calendarKeys, useCalendarChoices, useCalendarStatus, type CalendarProvider, type CalendarStatus } from '@/api/calendar'
import { errorMessage } from '@/api/client'
import { ErrorState, LoadingRows } from '@/components/page'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Field, Select } from '@/components/ui/form-controls'
import { Badge } from '@/components/ui/misc'
import { Switch } from '@/modules/forms/ui'
import { productName } from '@/lib/brand'

const LABEL: Record<CalendarProvider, string> = { google: 'Google Calendar', microsoft: 'Outlook Calendar' }

const RESULTS: Record<string, [ok: boolean, message: string]> = {
  connected: [true, 'Connected'],
  cancelled: [false, 'Nothing was connected'],
  missing_scopes: [false, 'Lead Orbit needs the permissions on the consent screen to work. Connect again and leave them all ticked.'],
  invalid_state: [false, 'That connection link expired or was opened in another browser. Please try again.'],
  other_connected: [false, 'Bookings sync with one calendar. Disconnect the other calendar first.'],
  error: [false, "Couldn't connect. Please try again."],
}

/** Account → Calendar: connect your own Google or Outlook calendar so booking pages skip times you're busy and new
 * bookings appear in your calendar, and Zoom for Zoom meetings on bookings. Hidden when none is set up on the server. */
export function CalendarCard() {
  const qc = useQueryClient()
  const status = useCalendarStatus()
  const [params, setParams] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState<null | 'calendar' | 'zoom'>(null)
  const s = status.data
  const choices = useCalendarChoices(!!s?.connected && s.can_list_calendars)

  // Back from the consent screen: /account?calendar=<result>#calendar
  const result = params.get('calendar')
  useEffect(() => {
    if (!result) return
    const r = RESULTS[result] ?? RESULTS.error
    if (r[0]) toast.success(r[1])
    else toast.error(r[1])
    const next = new URLSearchParams(params)
    next.delete('calendar')
    setParams(next, { replace: true })
    void qc.invalidateQueries({ queryKey: calendarKeys.status })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result])

  const shown = !!s && (s.configured || s.zoom.configured)
  useEffect(() => {
    if (shown && window.location.hash === '#calendar') document.getElementById('calendar')?.scrollIntoView({ behavior: 'smooth' })
  }, [shown])

  if (status.isLoading) return null
  if (status.isError) {
    return (
      <Card id="calendar">
        <CardHeader>
          <CardTitle>Calendar</CardTitle>
        </CardHeader>
        <ErrorState error={status.error} onRetry={() => status.refetch()} />
      </Card>
    )
  }
  if (!s || !shown) return null

  const connect = async (provider: CalendarProvider | 'zoom') => {
    setBusy(true)
    try {
      const { url } = await calendarApi.connect(provider)
      window.location.assign(url)
    } catch (e) {
      toast.error(errorMessage(e))
      setBusy(false)
    }
  }

  const save = async (body: { calendar_id?: string; check_conflicts?: boolean }) => {
    setBusy(true)
    try {
      qc.setQueryData<CalendarStatus>(calendarKeys.status, await calendarApi.update(body))
      toast.success('Calendar settings saved')
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const disconnect = async () => {
    setBusy(true)
    try {
      if (confirm === 'zoom') await calendarApi.disconnectZoom()
      else await calendarApi.disconnect()
      await qc.invalidateQueries({ queryKey: calendarKeys.status })
      qc.removeQueries({ queryKey: calendarKeys.calendars })
      toast.success(confirm === 'zoom' ? 'Zoom disconnected' : 'Calendar disconnected')
      setConfirm(null)
    } catch (e) {
      toast.error(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const name = s.provider ? LABEL[s.provider] : 'your calendar'
  const offered = (Object.keys(LABEL) as CalendarProvider[]).filter((p) => s.providers[p])

  return (
    <Card id="calendar" data-testid="calendar-card">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Calendar
          {s.configured &&
            (s.connected ? (
              <Badge variant="success">Connected</Badge>
            ) : s.status === 'revoked' ? (
              <Badge variant="warning">Needs reconnecting</Badge>
            ) : (
              <Badge variant="secondary">Not connected</Badge>
            ))}
        </CardTitle>
        <CardDescription>
          Connect your calendar so your booking pages only offer times you&apos;re free, and every booking with you is added to it. Your calendar doesn&apos;t
          email the visitor: {productName()} already sends their confirmation.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {s.configured && s.status === 'revoked' && (
          <p className="rounded-md border border-warning-border bg-warning-soft px-3 py-2 text-sm text-warning-strong" data-testid="calendar-revoked">
            {productName()} can no longer reach {name} (access was removed or expired). Reconnect it to keep bookings in sync.
          </p>
        )}
        {s.configured &&
          (s.connected ? (
            <>
              <div className="flex flex-wrap items-center gap-3">
                <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                  <CalendarCheck className="size-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium">{name}</div>
                  <div className="truncate text-xs text-muted-foreground">{s.account_email ?? 'Connected'}</div>
                </div>
                <Button size="sm" variant="outline" onClick={() => setConfirm('calendar')} disabled={busy} data-testid="calendar-disconnect">
                  Disconnect
                </Button>
              </div>
              <Field label="Add new bookings to" htmlFor="cal-target" hint={s.can_list_calendars ? undefined : 'Reconnect to choose another calendar.'}>
                {choices.isLoading ? (
                  <LoadingRows rows={1} />
                ) : (
                  <Select
                    id="cal-target"
                    value={s.calendar_id ?? 'primary'}
                    disabled={busy || !s.can_list_calendars || choices.isError}
                    onChange={(e) => void save({ calendar_id: e.target.value })}
                  >
                    {(choices.data ?? [{ id: s.calendar_id ?? 'primary', name: s.calendar_name ?? 'Primary calendar', primary: true }]).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Switch
                id="cal-conflicts"
                checked={s.check_conflicts}
                disabled={busy}
                onChange={(v) => void save({ check_conflicts: v })}
                label="Check for conflicts"
                hint={`Times you're busy in ${name} aren't offered on your booking pages.`}
              />
              {s.last_error && <p className="text-xs text-muted-foreground">Last problem talking to your calendar: {s.last_error}</p>}
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
                <CalendarX className="size-4" />
              </div>
              <div className="min-w-0 flex-1 text-sm text-muted-foreground">
                You&apos;ll be asked to let {productName()} see when you&apos;re busy and add booking events. It never reads your event details.
              </div>
              <div className="flex flex-wrap gap-2">
                {offered.map((p) => (
                  <Button key={p} size="sm" loading={busy} onClick={() => void connect(p)} data-testid={`calendar-connect-${p}`}>
                    {s.status === 'revoked' && s.provider === p ? `Reconnect ${LABEL[p]}` : `Connect ${LABEL[p]}`}
                  </Button>
                ))}
              </div>
            </div>
          ))}
        {s.configured && s.providers.microsoft && (
          <p className="text-xs text-muted-foreground">Teams links on booking pages need Outlook Calendar on a Microsoft 365 work or school account.</p>
        )}

        {s.zoom.configured && (
          <div className="flex flex-wrap items-center gap-3 border-t pt-4" data-testid="zoom-row">
            <div className={`flex size-8 shrink-0 items-center justify-center rounded-md ${s.zoom.connected ? 'bg-primary/10 text-primary' : 'bg-muted text-muted-foreground'}`}>
              <Video className="size-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-sm font-medium">
                Zoom
                {s.zoom.status === 'revoked' && <Badge variant="warning">Needs reconnecting</Badge>}
              </div>
              <div className="truncate text-xs text-muted-foreground">
                {s.zoom.connected ? (s.zoom.account_email ?? 'Connected') : 'A Zoom meeting for each booking on your Zoom booking pages.'}
              </div>
            </div>
            {s.zoom.connected ? (
              <Button size="sm" variant="outline" onClick={() => setConfirm('zoom')} disabled={busy} data-testid="zoom-disconnect">
                Disconnect
              </Button>
            ) : (
              <Button size="sm" variant="outline" loading={busy} onClick={() => void connect('zoom')} data-testid="zoom-connect">
                {s.zoom.status === 'revoked' ? 'Reconnect Zoom' : 'Connect Zoom'}
              </Button>
            )}
          </div>
        )}
      </CardContent>
      <ConfirmDialog
        open={!!confirm}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={confirm === 'zoom' ? 'Disconnect Zoom?' : `Disconnect ${name}?`}
        description={
          confirm === 'zoom'
            ? "New bookings on your Zoom booking pages won't get a meeting. Meetings already created stay in Zoom."
            : `Booking pages will stop checking ${name} and new bookings won't be added to it. Events already added stay in your calendar.`
        }
        confirmLabel="Disconnect"
        destructive
        loading={busy}
        onConfirm={() => void disconnect()}
      />
    </Card>
  )
}
